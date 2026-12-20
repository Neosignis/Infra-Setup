"""Acquire a bounded 15-word starter corpus, without requesting test videos.

Archive-order selection with one clip per publisher participant per label.
This is a development sample, not a representative performance benchmark.
Previous corpora/checkpoints/test locks are never modified. Resumable.
"""
import argparse
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import threading

from download_popsign_subset import BASE, MAX_CLIP, member_name
from expand_popsign import write_json
from grow_popsign_training import PersistentBudget, ResilientRanges
from neosignis.training.popsign_data import assert_disjoint, file_hash, filename_identity, metadata_map
from neosignis.training.popsign_vocabulary import LABELS, SCHEMA, checked_vocabulary_records


def select_members(reader, label, split_metadata, count):
    selected, participants = [], set()
    with tarfile.open(fileobj=reader, mode='r:') as archive:
        for index, member in enumerate(archive):
            if index >= 2000:
                raise ValueError('Archive inspection bound exceeded')
            name = member_name(member, label)
            if member.isdir():
                continue
            identity = filename_identity(member.name, label)
            if split_metadata.get(name.name) != identity:
                raise ValueError('Archive identity absent from official metadata')
            if not 0 < member.size <= MAX_CLIP or identity['signer_id'] in participants:
                continue
            participants.add(identity['signer_id'])
            selected.append({'label': label, 'source_member': member.name, **identity,
                             'archive_offset': member.offset_data, 'bytes': member.size})
            if len(selected) == count:
                return selected
    raise ValueError('Not enough different publisher participants')


def acquire(args):
    root, parent = args.output.resolve(), args.reuse.resolve()
    if root == parent or root.is_relative_to(parent):
        raise ValueError('Use a new sibling dataset directory')
    cap, floor = args.max_new_mib * 1024**2, 8 * 1024**3
    contract = {'labels': list(LABELS), 'clips_per_label': {'train': 8, 'val': 4},
                'reuse_manifest_sha256': file_hash(parent / 'manifest.json'),
                'new_video_cap_bytes': cap, 'transfer_cap_bytes': 1536 * 1024**2}
    if root.exists():
        manifest = json.loads((root / 'manifest.json').read_text())
        if manifest['acquisition_contract'] != contract:
            raise ValueError('Resume acquisition contract differs')
        if manifest['status'] == 'selected_original_videos_downloaded':
            checked_vocabulary_records(root)
            print('Already complete and byte verified', flush=True)
            return
    else:
        if shutil.disk_usage(root.parent).free < floor + cap + 3 * MAX_CLIP:
            raise ValueError('Preserve 8 GiB free plus the bounded acquisition')
        root.mkdir(mode=0o700)
        (root / 'provenance').mkdir()
        (root / 'selection').mkdir()
        for name in ('CC-BY-4.0.html', 'publisher-data-card.html', 'sources.json'):
            shutil.copyfile(parent / 'provenance' / name, root / 'provenance' / name)
        manifest = {'schema_version': SCHEMA, 'dataset': 'popsign_v1_0', 'category': 'game',
                    'published_license': 'CC BY 4.0', 'labels': list(LABELS),
                    'created_at': datetime.now(timezone.utc).isoformat(), 'status': 'preparing',
                    'acquisition_contract': contract, 'clips_per_label': contract['clips_per_label'],
                    'attribution': 'Starner et al., PopSign ASL v1.0, NeurIPS 2023; Georgia Tech and DPAN.',
                    'data_card_url': 'https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/',
                    'selection': 'archive order; one original per publisher participant per label and split',
                    'linguistic_review_completed': False, 'framing_review_completed': False,
                    'model_trained': False, 'test_video_files_acquired': 0,
                    'prior_three_sign_test_lock_unchanged': True,
                    'metadata_sha256': {}, 'records': [], 'new_video_bytes': 0}
        write_json(root / 'manifest.json', manifest)
    maps = {}
    for label in LABELS:
        page = root / 'provenance' / f'{label}.html'
        if not page.exists():
            url = f'https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/game/{label}/index.html'
            result = subprocess.run(['/usr/bin/curl', '--fail', '--silent', '--show-error', '--proto', '=https',
                                     '--max-time', '30', '--max-filesize', '2097152', url],
                                    capture_output=True, check=True, timeout=35)
            metadata_map(result.stdout.decode(), label)
            page.write_bytes(result.stdout)
        maps[label] = metadata_map(page.read_text(), label)
        if (label in manifest['metadata_sha256']
                and manifest['metadata_sha256'][label] != file_hash(page)):
            raise ValueError('Pinned publisher metadata changed')
        manifest['metadata_sha256'][label] = file_hash(page)
    assert_disjoint({s: {i['signer_id'] for m in maps.values() for i in m[s].values()}
                     for s in ('train', 'val', 'test')}, 'publisher participant across vocabulary')
    lock = {'status': 'publisher_metadata_reserved_no_video_acquired', 'labels': list(LABELS),
            'reserved_records': [{'label': label, 'source_member': name, **identity}
                                 for label in LABELS for name, identity in sorted(maps[label]['test'].items())]}
    lock_path = root / 'test-metadata-lock.json'
    if lock_path.exists() and json.loads(lock_path.read_text()) != lock:
        raise ValueError('Test metadata lock changed')
    if not lock_path.exists():
        write_json(lock_path, lock)
    manifest['test_metadata_lock_sha256'] = file_hash(lock_path)
    manifest['status'] = 'acquiring'
    manifest.pop('error', None)
    write_json(root / 'manifest.json', manifest)
    parent_records = json.loads((parent / 'manifest.json').read_text())['records']
    mutex = threading.RLock()
    class SharedBudget(PersistentBudget):
        def reserve(self, size):
            with mutex:
                super().reserve(size)
    budget = SharedBudget(contract['transfer_cap_bytes'], root / 'transfer-budget.json', {})
    pending_disk_bytes = 0

    @contextmanager
    def disk_reservation(size):
        # Reserve the actual pending clip sizes rather than a fixed worst-case
        # buffer. Concurrent curl temporary files and destination writes share
        # this reservation; all writes occur before it is released.
        nonlocal pending_disk_bytes
        with mutex:
            if shutil.disk_usage(root).free < floor + pending_disk_bytes + size:
                raise ValueError('Free-space reserve reached; resume sequentially or use external storage')
            pending_disk_bytes += size
        try:
            yield
        finally:
            with mutex:
                pending_disk_bytes -= size

    def run_label(label):
        for split, count in contract['clips_per_label'].items():
            reused = [r for r in parent_records if r['label'] == label and r['publisher_split'] == split]
            selected_reuse, seen = [], set()
            for record in reused:
                if record['signer_id'] not in seen:
                    selected_reuse.append(record)
                    seen.add(record['signer_id'])
                if len(selected_reuse) == count:
                    break
            reader = None
            if len(selected_reuse) == count:
                selected = selected_reuse
            else:
                selected_reuse = []
                reader = ResilientRanges(BASE + f'{split}/{label}.tar', budget)
                selection_path = root / 'selection' / f'{split}-{label}.json'
                if selection_path.exists():
                    saved = json.loads(selection_path.read_text())
                    if saved['source'] != reader.source:
                        raise ValueError('Source archive changed')
                    selected = saved['records']
                else:
                    selected = select_members(reader, label, maps[label][split], count)
                    write_json(selection_path, {'source': reader.source, 'records': selected})
            for record in selected:
                identity = filename_identity(record['source_member'], label)
                if maps[label][split].get(Path(record['source_member']).name) != identity:
                    raise ValueError('Selected identity absent from publisher metadata')
                token = hashlib.sha256(record['source_member'].encode()).hexdigest()[:24]
                relative = Path('videos') / split / label / f'{token}.mp4'
                target = root / relative
                with mutex:
                    previous = next((r for r in manifest['records'] if r['path'] == relative.as_posix()), None)
                if previous:
                    if target.is_symlink() or file_hash(target) != previous['sha256']:
                        raise ValueError('Resumed clip changed')
                    continue
                source = parent / record['path'] if selected_reuse else None
                if source:
                    if source.is_symlink() or not source.resolve().is_relative_to(parent) or file_hash(source) != record['sha256']:
                        raise ValueError('Reused fitting file changed')
                    payload = None
                    digest = record['sha256']
                # Keep this reservation through download AND destination write.
                with disk_reservation(0 if source else record['bytes']):
                    if not source:
                        reader.seek(record['archive_offset'])
                        payload = reader.read(record['bytes'])
                        if len(payload) != record['bytes'] or payload[4:8] != b'ftyp':
                            raise ValueError('Invalid original MP4 payload')
                        digest = hashlib.sha256(payload).hexdigest()
                    store_record(record, label, split, identity, token, relative, target, source, payload, digest)
            print(json.dumps({'label': label, 'split': split, 'clips': count}), flush=True)
            if reader:
                reader.close()

    def store_record(record, label, split, identity, token, relative, target, source, payload, digest):
        with mutex:
            if digest in {r['sha256'] for r in manifest['records']}:
                raise ValueError('Duplicate content in vocabulary')
            if (not source and (manifest['new_video_bytes'] + len(payload) > cap
                                or shutil.disk_usage(root).free < floor + len(payload))):
                raise ValueError('Local storage cap/reserve reached; safely resumable')
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                if target.is_symlink() or file_hash(target) != digest:
                    raise ValueError('Unrecorded destination differs')
            elif source:
                os.link(source, target)
            else:
                with target.open('xb') as stream:
                    stream.write(payload)
            if not source:
                manifest['new_video_bytes'] += len(payload)
            manifest['records'].append({'id': f'popsign-v1-{split}-{label}-{token}',
                'label': label, 'publisher_split': split, 'path': relative.as_posix(), **identity,
                'source_member': record['source_member'], 'bytes': record['bytes'], 'sha256': digest,
                'archive_offset': record['archive_offset'], 'source_url': BASE + f'{split}/{label}.tar',
                'reused_from': str(source) if source else None,
                'semantic_review': 'publisher_label_not_independently_reviewed', 'framing_review': 'pending'})
            write_json(root / 'manifest.json', manifest)
    try:
        with ThreadPoolExecutor(max_workers=getattr(args, 'workers', 3)) as pool:
            list(pool.map(run_label, LABELS))
        manifest['records'].sort(key=lambda r: (r['publisher_split'], LABELS.index(r['label']), r['source_member']))
        manifest['status'] = 'selected_original_videos_downloaded'
        manifest['local_video_bytes'] = sum(r['bytes'] for r in manifest['records'])
        write_json(root / 'manifest.json', manifest)
        checked_vocabulary_records(root)
        print(json.dumps({'status': 'complete', 'words': len(LABELS), 'records': len(manifest['records']),
                          'new_video_bytes': manifest['new_video_bytes']}), flush=True)
    except Exception as exc:
        manifest['status'], manifest['error'] = 'incomplete', str(exc)
        write_json(root / 'manifest.json', manifest)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('data/local/popsign-vocabulary-15-2026-11-25'))
    parser.add_argument('--reuse', type=Path, default=Path('data/local/popsign-expanded-2026-11-25'))
    parser.add_argument('--max-new-mib', type=int, default=1024)
    parser.add_argument('--workers', type=int, choices=(1, 2, 3), default=3,
                        help='Use 1 when resuming near the free-space reserve')
    args = parser.parse_args()
    if not 1 <= args.max_new_mib <= 1024:
        parser.error('Keep this local acquisition within 1 GiB')
    acquire(args)
