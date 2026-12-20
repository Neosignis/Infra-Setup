"""Fetch verified public source ranges inside AWS and finish existing S3 uploads.

Run in CloudShell. Uses its existing AWS identity; no credentials in this script
or its configuration. Only bounded 8 MiB parts are staged. Never deletes local
Mac files or provisions compute. Existing completed objects are not overwritten.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.parse import urlparse


def aws(service, operation, *args, missing=False):
    command = ['aws', service, operation, '--region', 'us-east-1', '--no-cli-pager',
               '--output', 'json', '--cli-connect-timeout', '15', '--cli-read-timeout', '120', *args]
    for attempt in range(5):
        result = subprocess.run(command, capture_output=True, text=True, timeout=600,
                                env={**os.environ, 'AWS_SDK_UA_APP_ID': 'AWSSkill-S3', 'AWS_MAX_ATTEMPTS': '3'})
        if result.returncode == 0:
            return json.loads(result.stdout) if result.stdout.strip() else {}
        if missing and any(t in result.stderr for t in ('(404)', 'NotFound', 'NoSuchKey')):
            return None
        if attempt == 4 or not any(t in result.stderr.lower() for t in (
                'connection', 'timed out', 'slowdown', 'requesttimeout', 'serviceunavailable', 'internalerror')):
            raise RuntimeError(result.stderr.strip()[:1500])
        time.sleep(min(2 ** attempt, 8))


def checksum(data):
    return base64.b64encode(hashlib.sha256(data).digest()).decode()


def composite(parts):
    return checksum(b''.join(bytes.fromhex(p['sha256']) for p in parts)) + '-' + str(len(parts))


def validate(target):
    if urlparse(target['source_url']).hostname not in ('signdata.cc.gatech.edu', 'huggingface.co'):
        raise ValueError('Expected an allowlisted public publisher source')
    if not target['source_url'].startswith('https://'):
        raise ValueError('HTTPS source required')
    proof_bytes = target['proof_json'].encode()
    if hashlib.sha256(proof_bytes).hexdigest() != target['proof_sha256']:
        raise ValueError('Pinned multipart proof changed')
    proof = json.loads(proof_bytes)
    if (proof['full_sha256'] != target['sha256'] or proof['bytes'] != target['bytes']
            or proof['part_size'] != 8 * 1024**2
            or sum(p['bytes'] for p in proof['parts']) != target['bytes']
            or [p['part_number'] for p in proof['parts']] != list(range(1, len(proof['parts']) + 1))
            or proof['composite_sha256'] != composite(proof['parts'])):
        raise ValueError('Multipart proof does not match the original source inventory')
    return proof


def verified(head, target, proof):
    full = base64.b64encode(bytes.fromhex(target['sha256'])).decode()
    if (not head or head.get('ContentLength') != target['bytes']
            or head.get('ServerSideEncryption') != 'AES256'
            or head.get('Metadata', {}).get('sha256') != target['sha256']
            or head.get('ChecksumSHA256') not in (full, proof['composite_sha256'])
            or not head.get('VersionId') or head['VersionId'] == 'null'):
        raise ValueError('Final S3 checksum, size, encryption or version differs; retain local originals')
    return head


def range_bytes(url, start, size, total):
    end = start + size - 1
    with tempfile.TemporaryDirectory(prefix='source-range-') as temp:
        root = Path(temp)
        body, headers = root / 'part.bin', root / 'headers.txt'
        # Add a bounded-range cache key; redirects remain HTTPS-only.
        source = url + ('&' if '?' in url else '?') + f'neosignis_range={start}-{end}'
        subprocess.run(['curl', '--location', '--fail', '--silent', '--show-error',
                        '--proto', '=https', '--proto-redir', '=https', '--retry', '4',
                        '--retry-delay', '2', '--max-time', '180', '--range', f'{start}-{end}',
                        '--max-filesize', str(size), '--header', 'Accept-Encoding: identity',
                        '--dump-header', str(headers), '--output', str(body), source],
                       check=True, capture_output=True, timeout=240)
        observed = {}
        for line in headers.read_text().splitlines():
            if line.startswith('HTTP/'):
                observed = {'status': int(line.split()[1])}
            elif ':' in line:
                key, value = line.split(':', 1)
                observed[key.lower()] = value.strip()
        if (observed.get('status') != 206
                or observed.get('content-range') != f'bytes {start}-{end}/{total}'
                or observed.get('content-encoding', 'identity') != 'identity'):
            raise ValueError('Publisher did not return the exact requested source range')
        data = body.read_bytes()
        if len(data) != size:
            raise ValueError('Truncated source range')
        return data


def finish(config, target):
    proof = validate(target)
    owner = ['--bucket', config['bucket'], '--expected-bucket-owner', config['account']]
    def head():
        return aws('s3api', 'head-object', *owner, '--key', target['key'], '--checksum-mode', 'ENABLED', missing=True)
    present = head()
    if present:
        verified(present, target, proof)
        print(target['name'] + ': already verified in S3; no source download needed', flush=True)
        return
    common = [*owner, '--key', target['key'], '--upload-id', target['upload_id']]
    parts = {p['PartNumber']: p for p in aws('s3api', 'list-parts', *common).get('Parts', [])}
    def check_part(expected, actual):
        encoded = base64.b64encode(bytes.fromhex(expected['sha256'])).decode()
        if actual.get('ChecksumSHA256') != encoded or actual.get('Size') != expected['bytes']:
            raise ValueError('Existing S3 part differs from pinned original source')
    missing = []
    for p in proof['parts']:
        if p['part_number'] in parts:
            check_part(p, parts[p['part_number']])
        else:
            missing.append(p)
    print(f"{target['name']}: reusing {len(parts)} parts; fetching {len(missing)} remaining parts directly inside AWS", flush=True)
    def transfer(part):
        number = part['part_number']
        data = range_bytes(target['source_url'], (number - 1) * proof['part_size'], part['bytes'], target['bytes'])
        if hashlib.sha256(data).hexdigest() != part['sha256']:
            raise ValueError('Public source part differs from inventoried original; refusing upload')
        with tempfile.TemporaryDirectory(prefix='verified-part-') as temp:
            path = Path(temp) / 'part.bin'
            path.write_bytes(data)
            try:
                result = aws('s3api', 'upload-part', *common, '--part-number', str(number), '--body', str(path),
                             '--checksum-algorithm', 'SHA256', '--checksum-sha256', checksum(data))
                if result.get('ChecksumSHA256') != checksum(data):
                    raise ValueError('Server part SHA256 mismatch')
            except RuntimeError:
                if head():
                    verified(head(), target, proof)  # The Mac may have just completed it.
                    return
                raise
        print(f"{target['name']}: source part {number}/{len(proof['parts'])} verified in S3", flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(transfer, missing))
    present = head()
    if not present:
        current = {p['PartNumber']: p for p in aws('s3api', 'list-parts', *common).get('Parts', [])}
        completed = []
        for part in proof['parts']:
            actual = current[part['part_number']]
            check_part(part, actual)
            completed.append({'PartNumber': part['part_number'], 'ETag': actual['ETag'],
                              'ChecksumSHA256': actual['ChecksumSHA256']})
        try:
            aws('s3api', 'complete-multipart-upload', *common, '--multipart-upload', json.dumps({'Parts': completed}),
                '--checksum-type', 'COMPOSITE', '--checksum-sha256', proof['composite_sha256'],
                '--mpu-object-size', str(target['bytes']), '--if-none-match', '*')
        except RuntimeError:
            if not head():
                raise
        present = head()
    verified(present, target, proof)
    print(target['name'] + ': COMPLETE — original content, all SHA256 part checks, size and S3 version verified', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    if config.get('schema_version') != 'neosignis.cloud-source-resume.v1':
        raise ValueError('Expected the reviewed source-resume configuration')
    identity = aws('sts', 'get-caller-identity')
    if identity['Account'] != config['account']:
        raise ValueError('Wrong AWS account: select the account that owns the dataset bucket')
    for target in config['targets']:
        finish(config, target)
    print('ALL CONFIGURED PUBLIC SOURCE OBJECTS VERIFIED IN S3', flush=True)


if __name__ == '__main__':
    main()
