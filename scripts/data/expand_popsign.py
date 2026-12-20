"""Acquire one original clip per publisher participant per pilot sign, with a test lock.

Preserves publisher train/val/test. Local and network growth are independently
bounded; never downloads a complete remote archive or preview video.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile

from download_popsign_subset import ArchiveRanges, BASE, Budget, MAX_CLIP, member_name
from neosignis.training.popsign_data import (
    SIGNS, SPLITS, file_hash, filename_identity, metadata_map, reserved_record, validate_partitions,
)

SCHEMA = 'neosignis.popsign-expanded.v1'


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + '.partial')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


class HeaderCachedRanges(ArchiveRanges):
    """A small header cache avoids separate HTTP requests for adjacent TAR reads."""
    def __init__(self, url, budget):
        super().__init__(url, budget)
        self.cache_start, self.cache = 0, b''

    def read(self, size=-1):
        if size == 0:
            return b''
        start = self.position
        if 0 <= size <= 512:
            if not (self.cache_start <= start and start + size <= self.cache_start + len(self.cache)):
                self.cache_start = start
                self.cache = super().read(min(8192, self.source['bytes'] - start))
            offset = start - self.cache_start
            result = self.cache[offset:offset + size]
            self.position = start + len(result)
            return result
        return super().read(size)


def acquire(args):
    root = args.output.resolve()
    root.parent.mkdir(parents=True, exist_ok=True)
    cap = args.max_local_mib * 1024**2
    if shutil.disk_usage(root.parent).free < 8 * 1024**3 + cap + MAX_CLIP * 2:
        raise ValueError('Preserve 8 GiB free plus local growth and temporary decode/download space')
    pages, maps = {}, {}
    for label in SIGNS:
        path = args.metadata / f'{label}-page-2026-11-23.html'
        maps[label] = metadata_map(path.read_text(), label)
        pages[label] = {'path': str(path), 'sha256': file_hash(path),
                        'url': f'https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/game/{label}/index.html'}
    # The same publisher groups must be present across the three selected signs.
    expected = {s: sorted({r['signer_id'] for r in maps[SIGNS[0]][s].values()}) for s in SPLITS}
    for label in SIGNS:
        for split in SPLITS:
            if {r['signer_id'] for r in maps[label][split].values()} != set(expected[split]):
                raise ValueError('Metadata participant coverage differs by label; review selection first')
    root.mkdir(mode=0o700, exist_ok=False)
    (root / 'provenance').mkdir()
    for label in SIGNS:
        shutil.copyfile(args.metadata / f'{label}-page-2026-11-23.html', root / 'provenance' / f'{label}.html')
    for name in ('CC-BY-4.0.html', 'publisher-data-card.html', 'sources.json'):
        shutil.copyfile(args.reuse / 'provenance' / name, root / 'provenance' / name)
    manifest = {'schema_version': SCHEMA, 'dataset': 'popsign_v1_0', 'category': 'game',
                'published_license': 'CC BY 4.0', 'status': 'acquiring',
                'publisher': 'Georgia Institute of Technology / Deaf Professional Arts Network',
                'data_card_url': 'https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/',
                'license_url': 'https://creativecommons.org/licenses/by/4.0/',
                'attribution': 'Starner et al., PopSign ASL v1.0, NeurIPS 2023; Georgia Tech and DPAN.',
                'license_snapshots_reused_from': str(args.reuse / 'provenance'),
                'created_at': datetime.now(timezone.utc).isoformat(),
                'selection': 'one original clip per normalized publisher participant ID per label; original partitions',
                'expected_participants': expected, 'metadata': pages, 'records': [], 'sources': [],
                'linguistic_review_completed': False, 'framing_review_completed': False,
                'signer_identity_independently_verified': False, 'model_trained': False,
                'test_used_for_model_evaluation': False, 'full_archives_downloaded': False}
    budget = Budget(args.max_transfer_mib * 1024**2)
    reused = json.loads((args.reuse / 'manifest.json').read_text())['records']
    local_bytes = 0

    def store(data, member, label, split, source, reused_from=None):
        nonlocal local_bytes
        if not 0 < len(data) <= MAX_CLIP or data[4:8] != b'ftyp':
            raise ValueError('Invalid original MP4 bytes')
        if local_bytes + len(data) > cap or shutil.disk_usage(root).free < 8 * 1024**3 + len(data):
            raise ValueError('Local growth cap reached; use a confirmed external/cloud destination')
        identity = filename_identity(member.name, label)
        name = hashlib.sha256(member.name.encode()).hexdigest()[:24]
        relative = Path('videos') / split / label / (name + '.mp4')
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open('xb') as target:
            target.write(data)
        local_bytes += len(data)
        record = {'id': f'popsign-v1-{split}-{label}-{name}', 'path': relative.as_posix(),
                  'publisher_split': split, 'label': label, **identity, 'source_member': member.name,
                  'source_url': source['url'], 'archive_offset': member.offset_data,
                  'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                  'semantic_review': 'publisher_label_not_independently_reviewed',
                  'framing_review': 'pending', 'reused_from': reused_from}
        manifest['records'].append(record)
        write_json(root / 'manifest.json', manifest)
        print(json.dumps({'acquired': len(manifest['records']), 'split': split, 'label': label,
                          'participant': identity['signer_id'], 'network_mib': round(budget.received / 1024**2, 2)}), flush=True)

    try:
        for split in SPLITS:
            for label in SIGNS:
                url = BASE + f'{split}/{label}.tar'
                # Keep existing byte-verified clips, one per participant, rather than re-download them.
                selected = set()
                for record in reused:
                    if record['publisher_split'] != split or record['label'] != label:
                        continue
                    original = PurePosixPath(record['source_member']).name
                    if original not in maps[label][split]:
                        raise ValueError('Reused original filename absent from publisher metadata')
                    participant = filename_identity(record['source_member'], label)['signer_id']
                    if participant in selected:
                        continue
                    path = args.reuse / record['path']
                    if path.is_symlink() or not path.resolve().is_relative_to(args.reuse.resolve()):
                        raise ValueError('Unsafe reuse path')
                    if path.stat().st_size != record['bytes'] or file_hash(path) != record['sha256']:
                        raise ValueError('Reused clip changed')
                    member = tarfile.TarInfo(record['source_member'])
                    member.offset_data = record['archive_offset']
                    store(path.read_bytes(), member, label, split, {'url': url}, str(path))
                    selected.add(participant)
                reader = HeaderCachedRanges(url, budget)
                manifest['sources'].append(reader.source)
                with reader, tarfile.open(fileobj=reader, mode='r:') as archive:
                    for index, member in enumerate(archive):
                        if index >= 1000:
                            raise ValueError('Archive member inspection bound reached')
                        name = member_name(member, label)
                        if member.isdir():
                            continue
                        if name.suffix != '.mp4' or not 0 < member.size <= MAX_CLIP:
                            continue
                        if name.name not in maps[label][split]:
                            raise ValueError('Archive video is absent from official filename metadata')
                        identity = filename_identity(member.name, label)
                        if identity['signer_id'] in selected:
                            continue
                        with archive.extractfile(member) as source:
                            data = source.read(member.size)
                        if len(data) != member.size:
                            raise ValueError('Truncated original video')
                        store(data, member, label, split, reader.source)
                        selected.add(identity['signer_id'])
                        if selected == set(expected[split]):
                            break
                if selected != set(expected[split]):
                    raise ValueError('Could not cover the expected publisher participants')
        validate_partitions(manifest['records'])
        lock = {'schema_version': 'neosignis.popsign-test-lock.v1',
                'status': 'reserved_no_model_evaluation',
                'created_at': datetime.now(timezone.utc).isoformat(),
                'policy': 'Never use test videos/labels for fitting, tuning, checkpoint selection or qualitative demos.',
                'reserved_records': [reserved_record(r) for r in manifest['records'] if r['publisher_split'] == 'test']}
        write_json(root / 'test-lock.json', lock)
        manifest['test_lock_sha256'] = file_hash(root / 'test-lock.json')
        manifest['status'] = 'selected_original_videos_downloaded'
    except Exception as exc:
        manifest['status'], manifest['error'] = 'partial_acquisition', str(exc)
        raise
    finally:
        manifest['transfer'] = {'cap_bytes': budget.maximum, 'reserved_bytes': budget.reserved,
                                'received_bytes': budget.received, 'range_requests': budget.requests}
        manifest['local_video_bytes'] = local_bytes
        manifest['local_cap_bytes'] = cap
        write_json(root / 'manifest.json', manifest)
        for split in SPLITS:
            records = [r for r in manifest['records'] if r['publisher_split'] == split]
            (root / f'{split}.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in records))
    print(json.dumps({'status': manifest['status'], 'counts': dict(Counter(r['publisher_split'] for r in manifest['records']))}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--metadata', type=Path, default=Path('data/local/popsign-planning-2026-11-21'))
    parser.add_argument('--reuse', type=Path, default=Path('data/local/popsign-training-pilot-2026-11-21'))
    parser.add_argument('--max-transfer-mib', type=int, default=1024)
    parser.add_argument('--max-local-mib', type=int, default=1024)
    args = parser.parse_args()
    if not all(1 <= n <= 1024 for n in (args.max_transfer_mib, args.max_local_mib)):
        parser.error('Use independent positive transfer/local limits up to 1024 MiB')
    acquire(args)


if __name__ == '__main__':
    main()
