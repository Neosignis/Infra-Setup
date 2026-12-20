"""Checksum-verified, resumable dataset offload and selective restore via AWS CLI.

No tar staging, decoding, training, or credentials in the manifest. Original
dataset manifests and holdout locks are backed up byte-for-byte. Public PopSign
and retired research use separate object prefixes. Small metadata remains local.
"""
import argparse
import base64
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time

ACCOUNT = '324793866495'
REGION = 'us-east-1'
BUCKET = f'neosignis-datasets-{ACCOUNT}-{REGION}'
PROFILE = 'neosignis-login'
TEXT = {'.json', '.jsonl', '.csv', '.tsv', '.md', '.txt', '.html', '.py', '.yaml', '.yml', '.toml'}


class SourceUnavailable(ValueError):
    pass


def sha256(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024**2), b''):
            value.update(block)
    return value.hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.partial')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def stamp(path):
    s = Path(path).stat()
    return {'device': s.st_dev, 'inode': s.st_ino, 'size': s.st_size, 'mtime_ns': s.st_mtime_ns}


def dataset_scopes(repo):
    names = ['how2sign', 'prepared', 'evaluation', 'reviews', 'runs', 'models/unisign',
             'popsign_v1_0', 'popsign-planning-2026-11-21', 'popsign-training-pilot-2026-11-21',
             'popsign-expanded-2026-11-23', 'popsign-expanded-2026-11-25',
             'popsign-vocabulary-15-2026-11-25',
             'models/popsign-pilot/rgb-cache.npz', 'models/popsign-expanded-baseline-2026-11-24/rgb-cache.npz']
    scopes = []
    for name in names:
        p = repo / 'data/local' / name
        if p.exists() and not p.is_symlink():
            group = 'popsign-v1' if ('popsign' in name and 'unisign' not in name) else 'research-retired'
            scopes.append({'id': name.replace('/', '--'), 'root': str(p.resolve()),
                           'restore_path': str(p.relative_to(repo)), 'group': group, 'namespace': 'project'})
    archive = Path.home() / 'Downloads/val_rgb_front_clips.zip'
    if archive.exists() and not archive.is_symlink():
        scopes.append({'id': 'downloads-how2sign-validation-zip', 'root': str(archive.resolve()),
                       'restore_path': archive.name, 'group': 'research-retired', 'namespace': 'downloads'})
    return scopes


def make_plan(scopes, bucket=BUCKET, profile=PROFILE):
    records, objects, cached, inode_entries = [], {}, {}, defaultdict(list)
    for scope in scopes:
        root = Path(scope['root'])
        if root.is_symlink() or root.resolve() != root:
            raise ValueError('Source scopes must be canonical paths without symlinks')
        files = [root] if root.is_file() else sorted(root.rglob('*'))
        for path in files:
            if not path.is_file() or path.is_symlink() or path.resolve() != path:
                continue
            if path.name == '.DS_Store' or '.locks' in path.parts:
                continue  # Finder metadata and live cache locks are not dataset artifacts.
            for attempt in range(3):
                before = stamp(path)
                identity = (before['device'], before['inode'], before['size'], before['mtime_ns'])
                digest = cached.get(identity)
                if digest is None:
                    digest = sha256(path)
                if stamp(path) == before:
                    cached[identity] = digest
                    break
            else:
                raise ValueError(f'Source keeps changing while hashing: {path}')
            key = f"datasets/{scope['group']}/objects/sha256/{digest[:2]}/{digest}"
            relative = Path(scope['restore_path']) / path.relative_to(root) if root.is_dir() else Path(scope['restore_path'])
            prune = path.suffix.lower() not in TEXT and path.name not in ('LICENSE', 'NOTICE', '.DS_Store')
            record = {'scope': scope['id'], 'namespace': scope['namespace'],
                      'path': str(path), 'restore_path': relative.as_posix(), 'stamp': before,
                      'sha256': digest, 'bytes': before['size'], 'key': key, 'prune_local': prune}
            records.append(record)
            objects.setdefault(key, {'key': key, 'sha256': digest, 'bytes': before['size']})
            inode_entries[(before['device'], before['inode'])].append((record, path.stat()))
        print(json.dumps({'inventoried': scope['id'], 'files_so_far': len(records)}), flush=True)
    if not records or len({r['path'] for r in records}) != len(records):
        raise ValueError('Empty or overlapping source scopes')
    reclaim = sum(rows[0][1].st_blocks * 512 for rows in inode_entries.values()
                  if all(r['prune_local'] for r, s in rows) and len(rows) == rows[0][1].st_nlink)
    return {'schema_version': 'neosignis.dataset-cloud-migration.v1',
            'created_at': datetime.now(timezone.utc).isoformat(), 'account': ACCOUNT,
            'bucket': bucket, 'profile': profile, 'region': REGION,
            'scopes': scopes, 'records': records, 'objects': list(objects.values()),
            'logical_source_bytes': sum(r['bytes'] for r in records),
            'unique_upload_bytes': sum(o['bytes'] for o in objects.values()),
            'estimated_reclaimable_allocated_bytes': reclaim,
            'metadata_kept_local': True, 'test_contents_decoded_or_evaluated': False,
            'external_asl_citizen_drive_available': False,
            'retained_runtime': ['data/local/call-language', 'data/local/models/popsign-pilot/model.pt',
                                 'data/local/models/popsign-expanded-baseline-2026-11-24/model.pt']}


class S3:
    def __init__(self, plan, state_root=None):
        self.bucket, self.profile, self.region = plan['bucket'], plan['profile'], plan['region']
        self.state_root = Path(state_root) if state_root else Path('data/local/cloud-migration-2026-11-26')

    def call(self, service, operation, *args, missing=False):
        command = ['aws', service, operation, '--profile', self.profile, '--region', self.region,
                   '--no-cli-pager', '--output', 'json', '--cli-connect-timeout', '15', '--cli-read-timeout', '120', *args]
        env = {**os.environ, 'AWS_SDK_UA_APP_ID': 'AWSSkill-S3', 'AWS_MAX_ATTEMPTS': '3'}
        for attempt in range(5):
            result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=6 * 60 * 60)
            if not result.returncode:
                return json.loads(result.stdout) if result.stdout.strip() else {}
            if missing and any(s in result.stderr for s in ('(404)', 'NoSuchKey', 'NotFound')):
                return None
            transient = any(s in result.stderr.lower() for s in (
                'connection was closed', 'timed out', 'read timeout', 'connect timeout', 'connection reset', 'could not connect',
                'slowdown', 'serviceunavailable', 'internalerror', 'requesttimeout'))
            if not transient or attempt == 4:
                raise RuntimeError(result.stderr.strip()[:1500])
            print(json.dumps({'retrying': operation, 'attempt': attempt + 2}), flush=True)
            time.sleep(min(2**(attempt + 1), 16))

    def head(self, key):
        return self.call('s3api', 'head-object', '--bucket', self.bucket, '--key', key,
                         '--expected-bucket-owner', ACCOUNT, '--checksum-mode', 'ENABLED', missing=True)

    def put(self, path, key, digest):
        if Path(path).stat().st_size > 32 * 1024**2:
            return self.multipart(path, key, digest)
        return self.call('s3api', 'put-object', '--bucket', self.bucket, '--key', key,
                         '--body', str(path), '--expected-bucket-owner', ACCOUNT,
                         '--server-side-encryption', 'AES256', '--storage-class', 'STANDARD',
                         '--checksum-algorithm', 'SHA256', '--checksum-sha256',
                         base64.b64encode(bytes.fromhex(digest)).decode(),
                         '--metadata', json.dumps({'sha256': digest}), '--if-none-match', '*')

    def get(self, key, path, version=None):
        args = ['--bucket', self.bucket, '--key', key, '--expected-bucket-owner', ACCOUNT,
                '--checksum-mode', 'ENABLED']
        if version:
            args += ['--version-id', version]
        return self.call('s3api', 'get-object', *args, str(path))

    def versions(self):
        return self.call('s3api', 'list-object-versions', '--bucket', self.bucket,
                         '--expected-bucket-owner', ACCOUNT, '--prefix', 'datasets/').get('Versions', [])

    def multipart(self, path, key, digest):
        directory = self.state_root / 'multipart'
        directory.mkdir(parents=True, exist_ok=True)
        proof = multipart_proof(path, digest)
        proof_path = directory / f'{digest}-proof.json'
        atomic_json(proof_path, proof)
        proof_hash = sha256(proof_path)
        proof_obj = {'key': f'multipart-proofs/sha256/{proof_hash}.json',
                     'sha256': proof_hash, 'bytes': proof_path.stat().st_size}
        ensure_object(self, proof_obj, [{'path': str(proof_path), 'stamp': stamp(proof_path)}])
        journal_path = directory / f'{digest}-upload.json'
        if journal_path.exists():
            journal = json.loads(journal_path.read_text())
            if journal['proof_sha256'] != proof_hash or journal['key'] != key:
                raise ValueError('Multipart resume differs from the original source')
        else:
            result = self.call('s3api', 'create-multipart-upload', '--bucket', self.bucket, '--key', key,
                               '--expected-bucket-owner', ACCOUNT, '--server-side-encryption', 'AES256',
                               '--storage-class', 'STANDARD', '--checksum-algorithm', 'SHA256',
                               '--checksum-type', 'COMPOSITE', '--metadata',
                               json.dumps({'sha256': digest, 'mpu-proof-sha256': proof_hash}))
            journal = {'key': key, 'upload_id': result['UploadId'], 'proof_sha256': proof_hash}
            atomic_json(journal_path, journal)
        common = ['--bucket', self.bucket, '--key', key, '--upload-id', journal['upload_id'],
                  '--expected-bucket-owner', ACCOUNT]
        uploaded = self.call('s3api', 'list-parts', *common).get('Parts', [])
        remote = {p['PartNumber']: p for p in uploaded}
        parts = []
        with Path(path).open('rb') as stream:
            for part in proof['parts']:
                chunk = stream.read(part['bytes'])
                if len(chunk) != part['bytes'] or hashlib.sha256(chunk).hexdigest() != part['sha256']:
                    raise ValueError('Source changed after multipart proof; local file retained')
                number = part['part_number']
                expected = base64.b64encode(bytes.fromhex(part['sha256'])).decode()
                prior = remote.get(number)
                if prior and (prior['Size'] != part['bytes'] or prior.get('ChecksumSHA256') != expected):
                    raise ValueError('Stored multipart part differs from the source proof')
                if not prior:
                    temp = directory / f'{digest}-part-{number}.bin'
                    temp.write_bytes(chunk)
                    try:
                        prior = self.call('s3api', 'upload-part', *common, '--part-number', str(number),
                                          '--body', str(temp), '--checksum-algorithm', 'SHA256',
                                          '--checksum-sha256', expected)
                    finally:
                        temp.unlink(missing_ok=True)
                    if prior.get('ChecksumSHA256') != expected:
                        raise ValueError('Server multipart checksum mismatch')
                    print(json.dumps({'multipart_part_verified': number, 'parts': len(proof['parts']),
                                      'object_sha256': digest}), flush=True)
                parts.append({'PartNumber': number, 'ETag': prior['ETag'], 'ChecksumSHA256': expected})
        result = self.call('s3api', 'complete-multipart-upload', *common,
                           '--multipart-upload', json.dumps({'Parts': parts}), '--checksum-type', 'COMPOSITE',
                           '--checksum-sha256', proof['composite_sha256'], '--mpu-object-size', str(proof['bytes']),
                           '--if-none-match', '*')
        return result

    def verification_object(self, obj, head):
        if not head or '-' not in head.get('ChecksumSHA256', ''):
            return obj
        digest = head.get('Metadata', {}).get('mpu-proof-sha256', '')
        if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
            raise ValueError('Multipart SHA256 proof is missing')
        key = f'multipart-proofs/sha256/{digest}.json'
        directory = self.state_root / 'multipart'
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f'{obj["sha256"]}-proof.json'
        if not path.exists() or sha256(path) != digest:
            proof_head = self.head(key)
            verify_head(proof_head, {'key': key, 'sha256': digest, 'bytes': proof_head['ContentLength']})
            self.get(key, path, proof_head['VersionId'])
        if sha256(path) != digest:
            raise ValueError('Multipart proof checksum differs')
        proof = json.loads(path.read_text())
        if (proof['full_sha256'] != obj['sha256'] or proof['bytes'] != obj['bytes']
                or sum(p['bytes'] for p in proof['parts']) != obj['bytes']
                or [p['part_number'] for p in proof['parts']] != list(range(1, len(proof['parts']) + 1))
                or composite_sha256(proof['parts']) != proof['composite_sha256']):
            raise ValueError('Multipart proof differs from original file inventory')
        return {**obj, 'composite_sha256': proof['composite_sha256'], 'proof_key': key, 'proof_sha256': digest}


def composite_sha256(parts):
    combined = hashlib.sha256(b''.join(bytes.fromhex(p['sha256']) for p in parts)).digest()
    return base64.b64encode(combined).decode() + '-' + str(len(parts))


def multipart_proof(path, expected_sha256, part_size=8 * 1024**2):
    before = stamp(path)
    parts, full = [], hashlib.sha256()
    with Path(path).open('rb') as stream:
        for number, chunk in enumerate(iter(lambda: stream.read(part_size), b''), 1):
            full.update(chunk)
            parts.append({'part_number': number, 'bytes': len(chunk), 'sha256': hashlib.sha256(chunk).hexdigest()})
    if full.hexdigest() != expected_sha256 or stamp(path) != before:
        raise ValueError('Large source differs from inventoried SHA256')
    return {'schema_version': 'neosignis.multipart-sha256-proof.v1', 'full_sha256': expected_sha256,
            'bytes': before['size'], 'part_size': part_size, 'parts': parts,
            'composite_sha256': composite_sha256(parts)}


def verify_head(head, obj):
    expected = obj.get('composite_sha256', base64.b64encode(bytes.fromhex(obj['sha256'])).decode())
    if (not head or head.get('ContentLength') != obj['bytes']
            or head.get('ChecksumSHA256') != expected
            or head.get('ServerSideEncryption') != 'AES256'
            or head.get('Metadata', {}).get('sha256') != obj['sha256']
            or not head.get('VersionId') or head['VersionId'] == 'null'):
        raise ValueError('Cloud size/checksum/encryption/version verification failed; local file retained')
    return {'key': obj['key'], 'sha256': obj['sha256'], 'bytes': obj['bytes'],
            'version_id': head['VersionId'], 'etag': head.get('ETag'),
            'checksum_sha256': head['ChecksumSHA256'],
            'proof_key': obj.get('proof_key'), 'proof_sha256': obj.get('proof_sha256'),
            'verified_at': datetime.now(timezone.utc).isoformat()}


def ensure_object(s3, obj, candidates):
    head = s3.head(obj['key'])
    if head is None:
        source = next((Path(r['path']) for r in candidates if Path(r['path']).is_file()
                       and not Path(r['path']).is_symlink() and stamp(r['path']) == r['stamp']), None)
        if source is None:
            raise SourceUnavailable('No unchanged local source for missing cloud object')
        try:
            s3.put(source, obj['key'], obj['sha256'])
        except RuntimeError:
            # The server may have accepted the conditional PUT before its
            # response was lost. Never repeat/overwrite an accepted object.
            head = s3.head(obj['key'])
            if head is None:
                raise
        head = s3.head(obj['key'])
    if hasattr(s3, 'verification_object'):
        obj = s3.verification_object(obj, head)
    return verify_head(head, obj)


def prune_verified(records):
    removed = []
    for record in records:
        path = Path(record['path'])
        if not record['prune_local'] or not path.exists():
            continue
        if path.is_symlink() or path.resolve() != path or stamp(path) != record['stamp']:
            raise ValueError('Local source changed since inventory; refusing removal')
        path.unlink()
        removed.append(record['path'])
    return removed


def initialize_bucket(s3):
    identity = s3.call('sts', 'get-caller-identity')
    if identity['Account'] != ACCOUNT:
        raise ValueError('Wrong AWS account')
    existing = s3.call('s3api', 'list-buckets')['Buckets']
    if s3.bucket not in {b['Name'] for b in existing}:
        s3.call('s3api', 'create-bucket', '--bucket', s3.bucket, '--object-ownership', 'BucketOwnerEnforced')
    owner = ['--bucket', s3.bucket, '--expected-bucket-owner', ACCOUNT]
    s3.call('s3api', 'put-public-access-block', *owner, '--public-access-block-configuration',
            json.dumps({k: True for k in ('BlockPublicAcls', 'IgnorePublicAcls', 'BlockPublicPolicy', 'RestrictPublicBuckets')}))
    s3.call('s3api', 'put-bucket-ownership-controls', *owner, '--ownership-controls',
            json.dumps({'Rules': [{'ObjectOwnership': 'BucketOwnerEnforced'}]}))
    s3.call('s3api', 'put-bucket-encryption', *owner, '--server-side-encryption-configuration',
            json.dumps({'Rules': [{'ApplyServerSideEncryptionByDefault': {'SSEAlgorithm': 'AES256'}}]}))
    s3.call('s3api', 'put-bucket-versioning', *owner, '--versioning-configuration', 'Status=Enabled')
    policy = {'Version': '2012-10-17', 'Statement': [{'Sid': 'DenyInsecureTransport',
              'Effect': 'Deny', 'Principal': '*', 'Action': 's3:*',
              'Resource': [f'arn:aws:s3:::{s3.bucket}', f'arn:aws:s3:::{s3.bucket}/*'],
              'Condition': {'Bool': {'aws:SecureTransport': 'false'}}}]}
    s3.call('s3api', 'put-bucket-policy', *owner, '--policy', json.dumps(policy))
    s3.call('s3api', 'put-bucket-lifecycle-configuration', *owner, '--lifecycle-configuration',
            json.dumps({'Rules': [{'ID': 'AbortUnfinishedUploadsOnly', 'Status': 'Enabled', 'Filter': {'Prefix': ''},
                                  'AbortIncompleteMultipartUpload': {'DaysAfterInitiation': 7}}]}))
    checks = {
        'public_access': s3.call('s3api', 'get-public-access-block', *owner),
        'encryption': s3.call('s3api', 'get-bucket-encryption', *owner),
        'ownership': s3.call('s3api', 'get-bucket-ownership-controls', *owner),
        'versioning': s3.call('s3api', 'get-bucket-versioning', *owner),
        'policy': s3.call('s3api', 'get-bucket-policy', *owner),
    }
    if (not all(checks['public_access']['PublicAccessBlockConfiguration'].values())
            or checks['versioning'].get('Status') != 'Enabled'):
        raise ValueError('Bucket protections were not applied')
    return checks


def offload(plan_path, workers=3, cleanup=False, s3=None, allow_missing=False):
    plan_path = Path(plan_path).resolve()
    plan = json.loads(plan_path.read_text())
    if plan.get('schema_version') != 'neosignis.dataset-cloud-migration.v1' or plan['account'] != ACCOUNT:
        raise ValueError('Unexpected migration manifest')
    s3 = s3 or S3(plan, plan_path.parent)
    manifest_hash = sha256(plan_path)
    prefix = f'snapshots/{plan_path.parent.name}/{manifest_hash}'
    manifest_obj = {'key': prefix + '/manifest.json', 'sha256': manifest_hash, 'bytes': plan_path.stat().st_size}
    ensure_object(s3, manifest_obj, [{'path': str(plan_path), 'stamp': stamp(plan_path)}])
    state_path = plan_path.with_name('progress.json')
    state = json.loads(state_path.read_text()) if state_path.exists() else {
        'manifest_sha256': manifest_hash, 'cloud_manifest_key': manifest_obj['key'],
        'status': 'uploading', 'verified_objects': {}, 'removed_local_files': []}
    if state['manifest_sha256'] != manifest_hash:
        raise ValueError('Progress belongs to another manifest')
    state['missing_objects'] = {}
    by_key = defaultdict(list)
    for record in plan['records']:
        by_key[record['key']].append(record)
    mutex = threading.Lock()
    def migrate_one(obj):
        receipt = ensure_object(s3, obj, by_key[obj['key']])
        with mutex:
            state['verified_objects'][obj['key']] = receipt
            atomic_json(state_path, state)  # Receipt is durable before any local unlink.
            removed = prune_verified(by_key[obj['key']]) if cleanup else []
            state['removed_local_files'] = sorted(set(state['removed_local_files']) | set(removed))
            atomic_json(state_path, state)
            print(json.dumps({'verified': len(state['verified_objects']), 'total': len(plan['objects']),
                              'cloud_bytes': sum(r['bytes'] for r in state['verified_objects'].values()),
                              'local_files_removed': len(state['removed_local_files']),
                              'free_GiB': round(shutil.disk_usage(plan_path.parent).free / 1024**3, 3)}), flush=True)
    stopped = threading.Event()
    def migrate(obj):
        if stopped.is_set():
            return
        try:
            migrate_one(obj)
        except SourceUnavailable as exc:
            if not allow_missing:
                stopped.set()
                raise
            with mutex:
                state['missing_objects'][obj['key']] = {
                    'bytes': obj['bytes'], 'paths': [r['path'] for r in by_key[obj['key']]], 'reason': str(exc)}
                atomic_json(state_path, state)
                print(json.dumps({'source_unavailable': obj['key'], 'continuing_other_datasets': True}), flush=True)
        except Exception:
            stopped.set()
            raise
    # One large archive alongside small objects begins freeing clips promptly.
    ordered = sorted(plan['objects'], key=lambda o: o['bytes'], reverse=True)
    big = [o for o in ordered if o['bytes'] >= 256 * 1024**2]
    small = [o for o in ordered if o['bytes'] < 256 * 1024**2]
    ordered = big[:1] + small + big[1:]
    state['status'] = 'uploading'
    state.pop('error', None)
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(migrate, obj) for obj in ordered]
            for future in as_completed(futures):
                future.result()
        if state['missing_objects']:
            state['status'] = 'incomplete_sources_unavailable'
            atomic_json(state_path, state)
            partial = plan_path.with_name('partial-receipt.json')
            atomic_json(partial, state)
            obj = {'key': prefix + '/partial-' + sha256(partial) + '.json',
                   'sha256': sha256(partial), 'bytes': partial.stat().st_size}
            ensure_object(s3, obj, [{'path': str(partial), 'stamp': stamp(partial)}])
            print(json.dumps({'status': state['status'], 'verified_objects': len(state['verified_objects']),
                              'unavailable_objects': len(state['missing_objects'])}), flush=True)
            return state
        state['status'] = 'complete_verified_and_offloaded' if cleanup else 'complete_verified_uploaded_local_retained'
        completion = plan_path.with_name('completion-offloaded.json' if cleanup else 'completion-uploaded.json')
        if completion.exists():
            saved = json.loads(completion.read_text())
            if saved['manifest_sha256'] != manifest_hash or saved['status'] != state['status']:
                raise ValueError('Completion receipt belongs to another snapshot')
            state['completed_at'] = saved['completed_at']
        else:
            state['completed_at'] = datetime.now(timezone.utc).isoformat()
            atomic_json(completion, {k: state[k] for k in ('manifest_sha256', 'cloud_manifest_key', 'status',
                                                          'completed_at', 'removed_local_files', 'verified_objects')})
        atomic_json(state_path, state)
        obj = {'key': prefix + '/' + completion.name, 'sha256': sha256(completion), 'bytes': completion.stat().st_size}
        ensure_object(s3, obj, [{'path': str(completion), 'stamp': stamp(completion)}])
        print(json.dumps({'status': state['status'], 'snapshot': f's3://{plan["bucket"]}/{prefix}/'}), flush=True)
    except Exception as exc:
        state['status'], state['error'] = 'incomplete_resumable', str(exc)
        atomic_json(state_path, state)
        raise
    return state


def restore(plan_path, scope_id, destination, s3=None, workers=1, min_free_bytes=0):
    plan = json.loads(Path(plan_path).read_text())
    selected = [r for r in plan['records'] if r['scope'] == scope_id]
    if not selected:
        raise ValueError('Unknown dataset scope; inspect the manifest scopes list')
    destination = Path(destination).resolve()
    s3 = s3 or S3(plan, Path(plan_path).parent)
    if workers not in (1, 2, 3):
        raise ValueError('Use one to three bounded restore workers')
    groups = defaultdict(list)
    for r in selected:groups[r['key']].append(r)
    mutex = threading.Lock()
    done = 0
    def restore_group(records):
        nonlocal done
        restored = None
        for record in records:
            target = destination / record['restore_path']
            if target.is_symlink() or not target.resolve().is_relative_to(destination):
                raise ValueError('Unsafe restore destination')
            if target.exists():
                if sha256(target) != record['sha256']:
                    raise ValueError('Restore would overwrite a different local file')
                restored = target
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_name(target.name + '.s3-restore-partial')
            if temp.is_symlink():
                raise ValueError('Unsafe partial restore path')
            if temp.exists():
                if temp.stat().st_size == record['bytes'] and sha256(temp) == record['sha256']:
                    temp.replace(target)
                    restored = target
                    continue
                # Only discard our failed download, never a complete target.
                temp.unlink()
            if restored is not None:
                os.link(restored, temp)
            else:
                if shutil.disk_usage(destination).free < min_free_bytes + workers * record['bytes']:
                    raise ValueError('Restore free-space reserve reached')
                head = s3.head(record['key'])
                obj = s3.verification_object(record, head) if hasattr(s3, 'verification_object') else record
                receipt = verify_head(head, obj)
                s3.get(record['key'], temp, receipt['version_id'])
            if temp.stat().st_size != record['bytes'] or sha256(temp) != record['sha256']:
                raise ValueError('Restored checksum differs; target not replaced')
            temp.replace(target)
            restored = target
        with mutex:
            done += len(records)
            if done % 10 == 0 or done == len(selected):
                print(json.dumps({'restore_scope': scope_id, 'verified_files': done, 'total': len(selected)}), flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(restore_group, groups.values()))
    return len(selected)


def finalize_exclusions(plan_path, exclusion_path, s3=None):
    """Close a verified migration while explicitly retaining authorized exclusions."""
    plan_path, exclusion_path = Path(plan_path), Path(exclusion_path)
    plan = json.loads(plan_path.read_text())
    state = json.loads(plan_path.with_name('progress.json').read_text())
    exclusions = json.loads(exclusion_path.read_text())
    if (state['manifest_sha256'] != sha256(plan_path)
            or exclusions.get('schema_version') != 'neosignis.cloud-migration-exclusions.v1'
            or not exclusions.get('authorization')):
        raise ValueError('Exclusions or progress do not match the migration')
    wanted = {o['key']: o for o in plan['objects']}
    excluded = {r['key']: r for r in exclusions['excluded_objects']}
    for key, entry in excluded.items():
        if (key not in wanted or entry['sha256'] != wanted[key]['sha256']
                or entry['bytes'] != wanted[key]['bytes']):
            raise ValueError('Exclusion not found in the original inventory')
    required = set(wanted) - set(excluded)
    if set(state['verified_objects']) != required:
        raise ValueError('Required objects remain unverified; keep migration incomplete')
    s3 = s3 or S3(plan)
    versions = {(v['Key'], v['VersionId'], v['Size']) for v in s3.versions()}
    for key in required:
        receipt = state['verified_objects'][key]
        if ((key, receipt['version_id'], receipt['bytes']) not in versions
                or receipt['sha256'] != wanted[key]['sha256']):
            raise ValueError('A verified cloud object version is no longer present')
    prefix = state['cloud_manifest_key'].rsplit('/', 1)[0]
    obj = {'key': prefix + '/exclusions-' + sha256(exclusion_path) + '.json',
           'sha256': sha256(exclusion_path), 'bytes': exclusion_path.stat().st_size}
    ensure_object(s3, obj, [{'path': str(exclusion_path.resolve()), 'stamp': stamp(exclusion_path)}])
    state.update(status='complete_verified_offloaded_with_authorized_exclusions',
                 excluded_objects=exclusions['excluded_objects'], exclusions_key=obj['key'],
                 completed_at=datetime.now(timezone.utc).isoformat())
    state.pop('error', None)
    state['missing_objects'] = {}
    receipt_path = plan_path.with_name('completion-with-exclusions.json')
    if receipt_path.exists():
        saved = json.loads(receipt_path.read_text())
        if saved['manifest_sha256'] != state['manifest_sha256'] or saved['excluded_objects'] != state['excluded_objects']:
            raise ValueError('Prior completion describes different exclusions')
        state['completed_at'] = saved['completed_at']
    else:
        atomic_json(receipt_path, state)
    obj = {'key': prefix + '/completion-with-exclusions.json', 'sha256': sha256(receipt_path),
           'bytes': receipt_path.stat().st_size}
    ensure_object(s3, obj, [{'path': str(receipt_path.resolve()), 'stamp': stamp(receipt_path)}])
    state['completion_key'] = obj['key']
    atomic_json(plan_path.with_name('progress.json'), state)
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('plan')
    p.add_argument('--output', type=Path, default=Path('data/local/cloud-migration-2026-11-26/manifest.json'))
    p = sub.add_parser('init-bucket')
    p.add_argument('--manifest', type=Path, required=True)
    p = sub.add_parser('upload')
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--workers', type=int, choices=(1, 2, 3), default=3)
    p.add_argument('--remove-verified-local', action='store_true')
    p.add_argument('--continue-missing-sources', action='store_true',
                   help='Migrate unaffected files; record missing sources without marking the snapshot complete')
    p = sub.add_parser('finalize-exclusions')
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--exclusions', type=Path, required=True)
    p = sub.add_parser('restore')
    p.add_argument('--manifest', type=Path, required=True)
    p.add_argument('--scope', required=True)
    p.add_argument('--destination', type=Path, required=True)
    p.add_argument('--workers', type=int, choices=(1, 2, 3), default=1)
    p.add_argument('--min-free-gib', type=float, default=0)
    args = parser.parse_args()
    if args.command == 'plan':
        if args.output.exists():
            parser.error('Manifest already exists; preserve it for resumable upload')
        repo = Path(__file__).resolve().parents[2]
        plan = make_plan(dataset_scopes(repo))
        atomic_json(args.output, plan)
        print(json.dumps({k: plan[k] for k in ('logical_source_bytes', 'unique_upload_bytes',
                                              'estimated_reclaimable_allocated_bytes')}, indent=2))
    elif args.command == 'init-bucket':
        plan = json.loads(args.manifest.read_text())
        atomic_json(args.manifest.with_name('bucket-protections.json'), initialize_bucket(S3(plan)))
        print('Private encrypted versioned bucket verified')
    elif args.command == 'upload':
        offload(args.manifest, args.workers, args.remove_verified_local, allow_missing=args.continue_missing_sources)
    elif args.command == 'finalize-exclusions':
        result = finalize_exclusions(args.manifest, args.exclusions)
        print(result['status'])
    else:
        print('Restored files:', restore(args.manifest, args.scope, args.destination,
                                         workers=args.workers, min_free_bytes=int(args.min_free_gib * 1024**3)))


if __name__ == '__main__':
    main()
