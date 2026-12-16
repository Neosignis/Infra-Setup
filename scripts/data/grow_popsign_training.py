"""Grow training repetitions only; preserve the parent validation and frozen test lock.

Indexes official TAR headers with bounded ranges, then acquires a balanced,
deterministic sample. Test videos are never requested, copied or opened.
Existing fitting clips are hard-linked after hash checks. Resume requires the
same parent, target, budgets and unchanged remote archive identities.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import time
import threading

from download_popsign_subset import BASE, Budget, MAX_CLIP, member_name
from expand_popsign import HeaderCachedRanges, write_json
from neosignis.training.popsign_data import (
    SIGNS, file_hash, filename_identity, fitting_records, metadata_map, validate_partitions,
)

SEED = 'neosignis-popsign-repetitions-2026-11-25'
SCHEMA = 'neosignis.popsign-expanded.v1'


def update_storage_accounting(manifest, parent_records):
    manifest.pop('transfer', None)  # Parent counters are ancestry, not this run.
    manifest.pop('local_cap_bytes', None)
    reused = sum(r['bytes'] for r in parent_records if r['publisher_split'] in ('train', 'val'))
    manifest['reused_fitting_video_bytes'] = reused
    manifest['local_video_bytes'] = sum(r['bytes'] for r in manifest['records'] if r['publisher_split'] in ('train', 'val'))
    manifest['reserved_test_video_bytes_in_parent'] = sum(r['bytes'] for r in parent_records if r['publisher_split'] == 'test')
    manifest['storage_note'] = 'Train/val files only; parent fitting originals are hard links, new recordings allocate new bytes. Test originals remain only in parent storage.'


class ResilientRanges(HeaderCachedRanges):
    def read(self, size=-1):
        start = self.tell()
        for attempt in range(3):
            try:
                return super().read(size)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                # Clear old header data as well as rewinding. A failed fill must
                # never make a previous cached header look valid at a new offset.
                self.position, self.cache_start, self.cache = start, start, b''
                if attempt == 2:
                    raise
                time.sleep(attempt + 1)


class PersistentBudget(Budget):
    """Reservations survive interruption, including unsuccessful range requests."""
    def __init__(self, maximum, path, previous):
        super().__init__(maximum)
        self.path = path
        saved = json.loads(path.read_text()) if path.exists() else {}
        for attr in ('reserved', 'received', 'requests'):
            setattr(self, attr, max(previous.get(attr, 0), saved.get(attr, 0)))
        if self.reserved > maximum:
            raise ValueError('Stored transfer reservations exceed the cap')

    def reserve(self, size):
        super().reserve(size)
        write_json(self.path, {k: getattr(self, k) for k in ('reserved', 'received', 'requests')})


def selected_additions(existing, indexes, per_participant):
    """Keep all parents; add different recording groups using a pinned hash order."""
    selected = []
    for label in SIGNS:
        parents = [r for r in existing if r['publisher_split'] == 'train' and r['label'] == label]
        participants = sorted({r['signer_id'] for r in parents})
        for participant in participants:
            kept = [r for r in parents if r['signer_id'] == participant]
            names = {r['source_member'] for r in kept}
            groups = {r['recording_group'] for r in kept}
            candidates = sorted((r for r in indexes[label] if r['signer_id'] == participant and r['source_member'] not in names
                                 and 0 < r['bytes'] <= MAX_CLIP),
                                key=lambda r: hashlib.sha256((SEED + r['source_member']).encode()).hexdigest())
            additions = []
            for record in candidates:
                if record['recording_group'] in groups:
                    continue
                additions.append(record)
                groups.add(record['recording_group'])
                if len(kept) + len(additions) >= per_participant:
                    break
            if len(kept) > per_participant or len(kept) + len(additions) != per_participant:
                raise ValueError('Insufficient distinct training recording groups for a balanced batch')
            selected.extend(additions)
    return selected


def index_archive(reader, metadata, output):
    if output.exists():
        cached = json.loads(output.read_text())
        if cached['source'] != reader.source:
            raise ValueError('Remote archive changed since indexing')
        entries = cached['entries']
        if cached['complete']:
            return entries
        reader.seek(cached['next_offset'])
    else:
        entries = []
    seen = {r['source_member'] for r in entries}
    label = output.stem
    next_offset = reader.tell()
    with tarfile.open(fileobj=reader, mode='r:') as archive:
        for count, member in enumerate(archive):
            if count + len(entries) > 2000:
                raise ValueError('Archive header inspection bound exceeded')
            name = member_name(member, label)
            next_offset = member.offset_data + (member.size + 511) // 512 * 512
            if member.isdir():
                continue
            if (name.name not in metadata or name.suffix != '.mp4'
                    or not 0 < member.size <= reader.source['bytes'] - member.offset_data):
                raise ValueError('Original archive member differs from official metadata/size limits')
            if member.name in seen:
                raise ValueError('Duplicate archive member')
            seen.add(member.name)
            identity = filename_identity(member.name, label)
            if identity != metadata[name.name]:
                raise ValueError('Publisher identity mismatch')
            entries.append({'label': label, 'source_member': member.name, 'archive_offset': member.offset_data,
                            'bytes': member.size, **identity})
            write_json(output, {'source': reader.source, 'complete': False, 'entries': entries,
                                'next_offset': next_offset})
            if len(entries) % 50 == 0:
                print(json.dumps({'indexing': label, 'headers': len(entries)}), flush=True)
    if {Path(r['source_member']).name for r in entries} != set(metadata):
        raise ValueError('Archive and official metadata coverage differ')
    write_json(output, {'source': reader.source, 'complete': True, 'entries': entries, 'next_offset': next_offset})
    return entries


def grow(args):
    parent, root = args.parent.resolve(), args.output.resolve()
    if root == parent or root.is_relative_to(parent):
        raise ValueError('Use a new sibling output, never change the parent dataset')
    parent_manifest = parent / 'manifest.json'
    parent_sha = file_hash(parent_manifest)
    if parent_sha != args.parent_sha256:
        raise ValueError('Parent manifest identity changed')
    original = json.loads(parent_manifest.read_text())
    fitting = fitting_records(parent, original)
    if original['dataset'] != 'popsign_v1_0' or original['status'] != 'selected_original_videos_downloaded':
        raise ValueError('Expected a complete PopSign parent')
    cap = args.max_new_mib * 1024**2
    root.parent.mkdir(parents=True, exist_ok=True)
    contract = {'parent_manifest_sha256': parent_sha, 'target_train_per_participant': args.train_per_participant,
                'new_video_cap_bytes': cap, 'transfer_cap_bytes': args.max_transfer_mib * 1024**2,
                'seed': SEED, 'frozen_test_lock_sha256': original['test_lock_sha256']}
    if root.exists():
        if not args.resume:
            raise ValueError('Output exists; use --resume with the same acquisition contract')
        manifest = json.loads((root / 'manifest.json').read_text())
        if manifest['growth_contract'] != contract:
            raise ValueError('Resume contract differs')
        if manifest['status'] == 'selected_original_videos_downloaded':
            for record in fitting_records(root, manifest):
                path = root / record['path']
                if path.is_symlink() or not path.resolve().is_relative_to(root) or file_hash(path) != record['sha256']:
                    raise ValueError('Completed fitting video changed')
            update_storage_accounting(manifest, original['records'])
            write_json(root / 'manifest.json', manifest)
            print(json.dumps({'status': 'already_complete', 'records': len(manifest['records'])}), flush=True)
            return
    else:
        if shutil.disk_usage(root.parent).free < 8 * 1024**3 + cap + 4 * MAX_CLIP:
            raise ValueError('Preserve 8 GiB free plus download growth and temporary files')
        root.mkdir(mode=0o700)
        (root / 'provenance').mkdir()
        (root / 'archive-index').mkdir()
        shutil.copyfile(parent / 'test-lock.json', root / 'test-lock.json')
        for path in (parent / 'provenance').iterdir():
            if path.is_file() and not path.is_symlink():
                shutil.copyfile(path, root / 'provenance' / path.name)
        for record in fitting:
            source, target = parent / record['path'], root / record['path']
            if source.is_symlink() or not source.resolve().is_relative_to(parent) or file_hash(source) != record['sha256']:
                raise ValueError('Parent fitting bytes changed')
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(source, target)
        manifest = {**original, 'status': 'acquiring', 'created_at': datetime.now(timezone.utc).isoformat(),
                    'growth_contract': contract, 'parent_directory': str(parent), 'records': list(original['records']),
                    'selection': 'unchanged parent partitions; deterministic balanced extra training repetitions',
                    'linguistic_review_completed': False, 'framing_review_completed': False,
                    'parent_review_confirmation_covers_new_records': False,
                    'test_content_in_this_directory': False, 'test_storage': str(parent),
                    'full_archives_downloaded': False, 'sources': [], 'new_video_bytes': 0,
                    'model_trained': False}
        write_json(root / 'manifest.json', manifest)

    manifest['status'] = 'acquiring'
    manifest.pop('error', None)
    readers, budgets = {}, {}
    try:
        maps = {label: metadata_map((root / 'provenance' / f'{label}.html').read_text(), label)['train'] for label in SIGNS}
        for label in SIGNS:
            # Previous transfer reservations count against resumable total caps.
            previous = manifest.get('transfer_by_label', {}).get(label, {})
            budget = budgets[label] = PersistentBudget(contract['transfer_cap_bytes'] // len(SIGNS),
                                                       root / 'archive-index' / f'{label}-budget.json', previous)
            readers[label] = ResilientRanges(BASE + f'train/{label}.tar', budget)
        manifest['sources'] = [reader.source for reader in readers.values()]
        write_json(root / 'manifest.json', manifest)
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = {label: pool.submit(index_archive, readers[label], maps[label], root / 'archive-index' / f'{label}.json') for label in SIGNS}
            indexes = {label: job.result() for label, job in jobs.items()}
        additions = None
        for target in range(args.train_per_participant, 1, -1):
            try:
                candidates = selected_additions(original['records'], indexes, target)
            except ValueError:
                continue
            if sum(r['bytes'] for r in candidates) <= cap:
                additions = candidates
                break
        if additions is None:
            raise ValueError('No complete balanced expansion tier fits the storage cap')
        manifest['effective_train_per_participant'] = target
        manifest['planned_additional_clips'] = len(additions)
        manifest['planned_additional_bytes'] = sum(r['bytes'] for r in additions)
        manifest['oversized_training_members_excluded'] = {label: sum(r['bytes'] > MAX_CLIP for r in rows) for label, rows in indexes.items()}
        write_json(root / 'manifest.json', manifest)
        print(json.dumps({'plan': 'balanced_training_only', 'additional_clips': len(additions),
                          'additional_mib': round(manifest['planned_additional_bytes'] / 1024**2, 2),
                          'per_participant': target}), flush=True)
        existing_names = {r['source_member'] for r in manifest['records']}
        known_hashes = {r['sha256'] for r in manifest['records']}
        for record in fitting_records(parent, original):
            path = root / record['path']
            if file_hash(path) != record['sha256']:
                raise ValueError('Reused fitting video changed')
        guard, stopping = threading.Lock(), threading.Event()
        def download_label(label):
            reader = readers[label]
            try:
                for entry in (row for row in additions if row['label'] == label):
                    if stopping.is_set():
                        return
                    with guard:
                        old = next((r for r in manifest['records'] if r['source_member'] == entry['source_member']), None)
                    if old is not None:
                        if file_hash(root / old['path']) != old['sha256']:
                            raise ValueError('Resumed video changed')
                        continue
                    if shutil.disk_usage(root).free < 8 * 1024**3 + entry['bytes'] * 2:
                        raise ValueError('Free-space floor reached')
                    reader.seek(entry['archive_offset'])
                    data = reader.read(entry['bytes'])
                    digest = hashlib.sha256(data).hexdigest()
                    if data[4:8] != b'ftyp':
                        raise ValueError('Invalid MP4')
                    identity = hashlib.sha256(entry['source_member'].encode()).hexdigest()[:24]
                    relative = Path('videos/train') / label / f'{identity}.mp4'
                    with guard:
                        if digest in known_hashes:
                            raise ValueError('Duplicate content; review before replacement')
                        if manifest['new_video_bytes'] + len(data) > cap or shutil.disk_usage(root).free < 8 * 1024**3 + len(data):
                            raise ValueError('Storage cap/free-space floor reached')
                        path = root / relative
                        path.parent.mkdir(parents=True, exist_ok=True)
                        temporary = path.with_suffix('.partial')
                        temporary.write_bytes(data)
                        temporary.replace(path)
                        record = {**entry, 'id': f'popsign-v1-train-{label}-{identity}', 'path': relative.as_posix(),
                                  'publisher_split': 'train', 'source_url': reader.url, 'sha256': digest,
                                  'semantic_review': 'publisher_label_new_recording_review_pending', 'framing_review': 'pending',
                                  'reused_from': None}
                        manifest['records'].append(record)
                        manifest['new_video_bytes'] += len(data)
                        known_hashes.add(digest)
                        existing_names.add(record['source_member'])
                        manifest['transfer_by_label'] = {name: {k: getattr(b, k) for k in ('reserved', 'received', 'requests')} for name, b in budgets.items()}
                        write_json(root / 'manifest.json', manifest)
                        print(json.dumps({'new_clips': len(manifest['records']) - len(original['records']),
                                          'target_new_clips': len(additions), 'local_new_mib': round(manifest['new_video_bytes'] / 1024**2, 2)}), flush=True)
            except BaseException:
                stopping.set()
                raise
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(download_label, label) for label in SIGNS]
            try:
                for job in jobs:
                    job.result()
            except BaseException:
                stopping.set()
                raise
        parent_ids = {r['id'] for r in original['records']}
        manifest['records'] = list(original['records']) + sorted(
            (r for r in manifest['records'] if r['id'] not in parent_ids),
            key=lambda r: (r['label'], r['signer_id'], r['source_member']))
        validate_partitions(manifest['records'])
        if ([r for r in manifest['records'] if r['publisher_split'] != 'train']
                != [r for r in original['records'] if r['publisher_split'] != 'train']):
            raise ValueError('Validation/test metadata changed')
        if file_hash(parent_manifest) != parent_sha or file_hash(root / 'test-lock.json') != original['test_lock_sha256']:
            raise ValueError('Frozen parent/reservation changed')
        fitting_records(root, manifest)
        manifest['status'] = 'selected_original_videos_downloaded'
        manifest.pop('error', None)
    except Exception as exc:
        manifest['status'], manifest['error'] = 'partial_acquisition', str(exc)
        raise
    finally:
        update_storage_accounting(manifest, original['records'])
        manifest['transfer_by_label'] = {label: {k: getattr(b, k) for k in ('reserved', 'received', 'requests')} for label, b in budgets.items()}
        for reader in readers.values():
            reader.close()
        write_json(root / 'manifest.json', manifest)
        for split in ('train', 'val', 'test'):
            (root / f'{split}.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in manifest['records'] if r['publisher_split'] == split))
    print(json.dumps({'status': manifest['status'], 'counts': dict(Counter(r['publisher_split'] for r in manifest['records']))}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent', type=Path, default=Path('data/local/popsign-expanded-2026-11-23'))
    parser.add_argument('--parent-sha256', default='f57085de1a4354e26b484a70496e7c1625a35522c37ccc89a9422df581ae78bb')
    parser.add_argument('--output', type=Path, default=Path('data/local/popsign-expanded-2026-11-25'))
    parser.add_argument('--train-per-participant', type=int, default=5)
    parser.add_argument('--max-new-mib', type=int, default=2048)
    parser.add_argument('--max-transfer-mib', type=int, default=3072)
    parser.add_argument('--resume', action='store_true')
    args = parser.parse_args()
    if not (2 <= args.train_per_participant <= 5 and 1 <= args.max_new_mib <= 2048 and 1 <= args.max_transfer_mib <= 3072):
        parser.error('Use 2–5 training repetitions, at most 2048 MiB new storage and 3072 MiB transfer')
    grow(args)


if __name__ == '__main__':
    main()
