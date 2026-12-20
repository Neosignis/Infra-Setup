"""Publisher-metadata checks and immutable PopSign test reservations.

Filename IDs are pseudonymous publisher groups, not biometric identification.
No semantic label or hand/body framing approval is inferred from these checks.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

SPLITS = ('train', 'val', 'test')
SIGNS = ('hello', 'yes', 'no')


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(1024**2), b''):
            digest.update(chunk)
    return digest.hexdigest()


def filename_identity(name, label):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or '\\' in name or len(path.parts) > 2:
        raise ValueError('Unsafe publisher filename')
    if len(path.parts) == 2 and path.parts[0] != label:
        raise ValueError('Archive label differs from filename label')
    # Publisher thankyou metadata includes a trailing "-done" export suffix.
    # It does not change participant, recording timestamp, or segment identity.
    match = re.fullmatch(
        r'(?:gtsignstudy)?(4a\.\d{4})-' + re.escape(label)
        + r'-(\d{4}_\d{2}_\d{2}_\d{2}_\d{2}_\d{2}\.\d{3})-(\d+)(?:-done)?\.mp4', path.name)
    if not match:
        raise ValueError('Unknown publisher filename or inconsistent label')
    participant, stamp, segment = match.groups()
    return {'signer_id': participant, 'recording_group': f'{participant}:{stamp}',
            'recording_timestamp': stamp, 'segment': int(segment),
            'identity_source': 'publisher_filename_prefix_normalized'}


def metadata_map(html, label):
    # Parse data only; never evaluate the publisher's JavaScript.
    match = re.search(r"sourceMap=JSON\.parse\('([^']+)'\)", html)
    if not match:
        raise ValueError('Official original-filename metadata missing')
    source = json.loads(match.group(1))
    result = {}
    for split in SPLITS:
        names = list(source[split]['orig_name'].values())
        if not names or len(names) != len(set(names)):
            raise ValueError('Empty or duplicate original-filename metadata')
        result[split] = {name: filename_identity(name, label) for name in names}
    assert_disjoint({s: {r['signer_id'] for r in records.values()}
                     for s, records in result.items()}, 'publisher participant')
    return result


def assert_disjoint(groups, kind):
    for i, split in enumerate(SPLITS):
        for other in SPLITS[i + 1:]:
            if groups.get(split, set()) & groups.get(other, set()):
                raise ValueError(f'{kind} overlap between {split} and {other}')


def reserved_record(record):
    return {key: record[key] for key in
            ('id', 'path', 'sha256', 'bytes', 'label', 'publisher_split', 'signer_id', 'recording_group')}


def validate_partitions(records):
    if not records or len({r['id'] for r in records}) != len(records):
        raise ValueError('Empty or duplicate record identities')
    if len({r['path'] for r in records}) != len(records):
        raise ValueError('Duplicate local paths')
    for record in records:
        if record['publisher_split'] not in SPLITS or record['label'] not in SIGNS:
            raise ValueError('Unknown label or partition')
        identity = filename_identity(record['source_member'], record['label'])
        if any(record[k] != identity[k] for k in ('signer_id', 'recording_group')):
            raise ValueError('Publisher filename identity changed')
    for key in ('sha256', 'signer_id', 'recording_group'):
        groups = {s: {r[key] for r in records if r['publisher_split'] == s} for s in SPLITS}
        assert_disjoint(groups, key)
    hashes = [r['sha256'] for r in records]
    if len(hashes) != len(set(hashes)):
        raise ValueError('Duplicate content, including within a partition')
    for split in SPLITS:
        if {r['label'] for r in records if r['publisher_split'] == split} != set(SIGNS):
            raise ValueError('Each partition must cover all three labels')


def fitting_records(root, manifest):
    """Validate reservation metadata, returning only train/val; never open test videos."""
    root = Path(root).resolve()
    lock_path = root / 'test-lock.json'
    if lock_path.is_symlink() or file_hash(lock_path) != manifest.get('test_lock_sha256'):
        raise ValueError('Frozen test lock changed')
    lock = json.loads(lock_path.read_text())
    records = manifest['records']
    validate_partitions(records)
    reserved = [reserved_record(r) for r in records if r['publisher_split'] == 'test']
    if (lock.get('status') != 'reserved_no_model_evaluation'
            or lock.get('reserved_records') != reserved):
        raise ValueError('Reserved test identities changed')
    return [r for r in records if r['publisher_split'] in ('train', 'val')]
