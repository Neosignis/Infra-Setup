"""Restore missing fitting clips from official ranges when S3 login is unavailable.

Reuses the recorded original offsets, strict HTTPS range reader, and complete
file SHA256. Never changes the original manifest, labels, or test reservation.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import threading

from download_popsign_subset import BASE, MAX_CLIP
from expand_popsign import write_json
from grow_popsign_training import PersistentBudget, ResilientRanges
from neosignis.training.popsign_data import file_hash, filename_identity
from neosignis.training.popsign_vocabulary import SCHEMA, checked_vocabulary_records


def restore(root, max_transfer_mib=1024):
    root = root.resolve()
    manifest_path = root / 'manifest.json'
    manifest_sha = file_hash(manifest_path)
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('schema_version') != SCHEMA or manifest.get('dataset') != 'popsign_v1_0':
        raise ValueError('Expected the pinned vocabulary manifest')
    records = manifest['records']
    pending = []
    for r in records:
        target = root / r['path']
        if target.is_symlink() or not target.resolve().is_relative_to(root):
            raise ValueError('Unsafe source restore target')
        if (r['publisher_split'] not in ('train', 'val') or r['label'] not in manifest['labels']
                or r['source_url'] != BASE + f"{r['publisher_split']}/{r['label']}.tar"
                or not 0 < r['bytes'] <= MAX_CLIP
                or filename_identity(r['source_member'], r['label'])['signer_id'] != r['signer_id']):
            raise ValueError('Unexpected original fitting source')
        if target.exists():
            if target.stat().st_size != r['bytes'] or file_hash(target) != r['sha256']:
                raise ValueError('Existing fitting file differs; do not overwrite')
        else:
            pending.append(r)
    if shutil.disk_usage(root).free < 8 * 1024**3 + sum(r['bytes'] for r in pending) + 3 * MAX_CLIP:
        raise ValueError('Restore must preserve 8 GiB free plus remaining inputs')
    state_root = root.parent / 'popsign-source-restore-2026-11-27'
    state_root.mkdir(exist_ok=True)
    mutex = threading.Lock()
    class Budget(PersistentBudget):
        def reserve(self, size):
            with mutex:super().reserve(size)
    budget = Budget(max_transfer_mib * 1024**2, state_root / 'transfer-budget.json', {})
    groups = {}
    for r in pending:groups.setdefault(r['source_url'], []).append(r)
    count = 0
    def acquire_group(item):
        nonlocal count
        url, rows = item
        with ResilientRanges(url, budget) as source:
            for r in rows:
                source.seek(r['archive_offset'])
                payload = source.read(r['bytes'])
                digest = __import__('hashlib').sha256(payload).hexdigest()
                if len(payload) != r['bytes'] or digest != r['sha256']:
                    raise ValueError('Publisher bytes differ from pinned original; target not written')
                target = root / r['path']
                target.parent.mkdir(parents=True, exist_ok=True)
                partial = target.with_name(target.name + '.publisher-restore-partial')
                with mutex:
                    if target.exists() or partial.is_symlink():
                        raise ValueError('Restore destination changed')
                    if shutil.disk_usage(root).free < 8 * 1024**3 + len(payload):
                        raise ValueError('Restore free-space reserve reached')
                    partial.write_bytes(payload)
                    partial.replace(target)
                    old_partial = target.with_name(target.name + '.s3-restore-partial')
                    if old_partial.is_file() and not old_partial.is_symlink():old_partial.unlink()
                    count += 1
                    print(json.dumps({'restored_from_publisher': count, 'missing_at_start': len(pending),
                                      'label': r['label'], 'split': r['publisher_split']}), flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(acquire_group, groups.items()))
    checked = checked_vocabulary_records(root)
    if file_hash(manifest_path) != manifest_sha:
        raise ValueError('Original vocabulary manifest changed')
    write_json(state_root / 'receipt.json', {'status': 'exact_original_fitting_bytes_restored',
        'dataset_manifest_sha256': manifest_sha, 'restored_from_publisher': count,
        'total_fitting_records': len(checked), 'test_video_bodies_requested': 0,
        'full_archives_downloaded': False, 'aws_credentials_required': False,
        'transfer_reservations': budget.reserved})
    print(f'ALL {len(checked)} FITTING CLIPS RESTORED AND HASH VERIFIED', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path('data/local/popsign-vocabulary-15-2026-11-25'))
    parser.add_argument('--max-transfer-mib', type=int, default=1024)
    args = parser.parse_args()
    if not 1 <= args.max_transfer_mib <= 1024:
        parser.error('Keep recovery range requests within 1 GiB')
    restore(args.data, args.max_transfer_mib)
