"""Download a bounded subset of original PopSign TAR members, preserving splits.

Uses exact HTTPS ranges; never falls back to downloading a full archive. This is
an archive-order process pilot, not a representative sample or ASL validation.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile


BASE = 'https://signdata.cc.gatech.edu/data/popsign_v1_0/game/'
CARD = 'https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/'
MAX_CLIP = 16 * 1024**2


def parse_headers(text):
    result = {}
    for line in text.splitlines():
        if line.startswith('HTTP/'):
            result = {'status': int(line.split()[1])}
        elif ':' in line:
            key, value = line.split(':', 1)
            result[key.lower()] = value.strip()
    return result


def check_range(headers, start, end, source):
    if (headers.get('status') != 206
            or headers.get('content-range') != f'bytes {start}-{end}/{source["bytes"]}'
            or headers.get('etag') != source['etag']
            or headers.get('content-encoding', 'identity') != 'identity'):
        raise ValueError('Publisher did not return the exact unchanged archive range')


class Budget:
    def __init__(self, maximum):
        self.maximum, self.reserved, self.received, self.requests = maximum, 0, 0, 0

    def reserve(self, size):
        if size <= 0 or self.reserved + size > self.maximum:
            raise ValueError('Transfer budget reached; refusing a full archive fallback')
        self.reserved += size
        self.requests += 1


class ArchiveRanges(io.RawIOBase):
    def __init__(self, url, budget):
        super().__init__()
        if not re.fullmatch(re.escape(BASE) + r'(train|val|test)/[A-Za-z0-9_-]+\.tar', url):
            raise ValueError('Expected an official PopSign partition archive')
        self.url, self.budget, self.position = url, budget, 0
        result = subprocess.run([
            '/usr/bin/curl', '--head', '--fail', '--silent', '--show-error',
            '--proto', '=https', '--max-time', '30', url,
        ], check=True, capture_output=True, text=True, timeout=35)
        headers = parse_headers(result.stdout)
        if (headers.get('status') != 200 or headers.get('accept-ranges') != 'bytes'
                or not headers.get('etag') or 'application/x-tar' not in headers.get('content-type', '')):
            raise ValueError('Expected a TAR archive with range support and entity tag')
        self.source = {'url': url, 'bytes': int(headers['content-length']),
                       'etag': headers['etag'], 'last_modified': headers.get('last-modified')}

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        target = offset + (0 if whence == 0 else self.position if whence == 1 else self.source['bytes'])
        if whence not in (0, 1, 2) or not 0 <= target <= self.source['bytes']:
            raise ValueError('Invalid archive seek')
        self.position = target
        return target

    def read(self, size=-1):
        if size < 0 or size > MAX_CLIP:
            raise ValueError('Unbounded or oversized archive read')
        size = min(size, self.source['bytes'] - self.position)
        if not size:
            return b''
        self.budget.reserve(size)
        start, end = self.position, self.position + size - 1
        with tempfile.TemporaryDirectory(prefix='neosignis-popsign-range-') as temp:
            root = Path(temp)
            headers, payload = root / 'headers', root / 'body'
            subprocess.run([
                '/usr/bin/curl', '--fail', '--silent', '--show-error', '--proto', '=https',
                '--max-time', '60', '--range', f'{start}-{end}', '--max-filesize', str(size),
                '--header', 'Accept-Encoding: identity', '--header', f'If-Match: {self.source["etag"]}',
                '--dump-header', str(headers), '--output', str(payload),
                self.url + f'?neosignis_range={start}-{end}',
            ], check=True, capture_output=True, timeout=65)
            check_range(parse_headers(headers.read_text()), start, end, self.source)
            data = payload.read_bytes()
        self.budget.received += len(data)
        if len(data) != size:
            raise ValueError('Incomplete archive member range')
        self.position += size
        return data


def member_name(member, sign):
    name = PurePosixPath(member.name)
    if (name.is_absolute() or '..' in name.parts or '\\' in member.name
            or not name.parts or name.parts[0] != sign or ':' in member.name):
        raise ValueError('Unsafe or incorrectly labelled archive member')
    if not (member.isdir() or member.isfile()):
        raise ValueError('Links and special archive members are not accepted')
    return name


def acquire_members(reader, root, sign, split, count, records):
    seen, acquired = set(), 0
    with tarfile.open(fileobj=reader, mode='r:') as archive:
        for index, member in enumerate(archive):
            if index >= 1000:
                raise ValueError('Archive inspection member bound reached')
            name = member_name(member, sign)
            if member.isdir():
                continue
            if str(name) in seen:
                raise ValueError('Duplicate archive member')
            seen.add(str(name))
            if name.suffix.lower() != '.mp4' or not 0 < member.size <= MAX_CLIP:
                continue
            # A generated local name avoids trusting archive paths for extraction.
            identity = hashlib.sha256(str(name).encode()).hexdigest()[:24]
            relative = Path('videos') / split / sign / (identity + '.mp4')
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as stream:
                data = stream.read(member.size + 1)
            if len(data) != member.size or data[4:8] != b'ftyp':
                raise ValueError('Incomplete or unexpected MP4 member')
            with destination.open('xb') as target:
                target.write(data)
            records.append({'id': f'popsign-v1-{split}-{sign}-{identity}', 'label': sign,
                            'publisher_split': split, 'path': relative.as_posix(),
                            'source_url': reader.source['url'], 'source_member': str(name),
                            'archive_offset': member.offset_data, 'bytes': len(data),
                            'sha256': hashlib.sha256(data).hexdigest(), 'signer_id': None})
            acquired += 1
            print(json.dumps({'sign': sign, 'split': split, 'clips': acquired,
                              'transfer_mib': round(reader.budget.received / 1024**2, 2)}), flush=True)
            if acquired == count:
                return
    raise ValueError(f'Only {acquired} eligible videos found for {split}/{sign}')


def verify(root):
    root = Path(root).resolve()
    manifest = json.loads((root / 'manifest.json').read_text())
    seen = set()
    for record in manifest['records']:
        path = root / record['path']
        if (path.is_symlink() or not path.resolve().is_relative_to(root)
                or record['path'] in seen or path.stat().st_size != record['bytes']
                or hashlib.sha256(path.read_bytes()).hexdigest() != record['sha256']):
            raise ValueError('Local subset integrity check failed')
        seen.add(record['path'])
    return {'status': 'local_hashes_verified', 'clips': len(seen)}


def verify_videos(root):
    """Fully decode selected video streams; this does not validate ASL meaning."""
    import av
    root = Path(root)
    verify(root)
    manifest = json.loads((root / 'manifest.json').read_text())
    checked = []
    for record in manifest['records']:
        timestamps, dimensions = [], None
        with av.open(root / record['path'], format='mov', options={'enable_drefs': '0'}) as video:
            if len(video.streams.video) != 1:
                raise ValueError('Expected a single video stream')
            stream = video.streams.video[0]
            stream.codec_context.thread_count = 1
            for count, frame in enumerate(video.decode(video=0), 1):
                if count > 900 or not (0 < frame.width <= 4096 and 0 < frame.height <= 4096):
                    raise ValueError('Video exceeds bounded decoding limits')
                if dimensions is not None and dimensions != (frame.width, frame.height):
                    raise ValueError('Changing source video dimensions')
                dimensions = frame.width, frame.height
                if frame.pts is None or frame.time_base is None:
                    raise ValueError('Source frame lacks timing')
                stamp = frame.pts * frame.time_base
                if timestamps and stamp <= timestamps[-1]:
                    raise ValueError('Source frame timestamps do not increase')
                timestamps.append(stamp)
            if not timestamps:
                raise ValueError('No video frames decoded')
            checked.append({'id': record['id'], 'frames': len(timestamps),
                            'width': dimensions[0], 'height': dimensions[1],
                            'last_pts_ms': float((timestamps[-1] - timestamps[0]) * 1000),
                            'fps_metadata': str(stream.average_rate),
                            'audio_streams': len(video.streams.audio)})
        print(json.dumps({'decoded': len(checked), 'total': len(manifest['records'])}), flush=True)
    train = {r['sha256'] for r in manifest['records'] if r['publisher_split'] == 'train'}
    val = {r['sha256'] for r in manifest['records'] if r['publisher_split'] == 'val'}
    report = {'status': 'all_selected_videos_decoded', 'records': checked,
              'exact_train_validation_duplicate_hashes': sorted(train & val),
              'linguistic_review_completed': False, 'signer_disjointness_verified': False}
    (root / 'decode-report.json').write_text(json.dumps(report, indent=2) + '\n')
    if train & val:
        raise ValueError('Exact duplicate videos occur in both fitting and validation')
    return {'status': report['status'], 'clips': len(checked), 'exact_cross_split_duplicates': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--signs', nargs='+', default=['hello', 'yes', 'no'])
    parser.add_argument('--train-per-sign', type=int, default=12)
    parser.add_argument('--val-per-sign', type=int, default=3)
    parser.add_argument('--max-transfer-mib', type=int, default=512)
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--decode', action='store_true', help='With --verify, also decode every video using PyAV')
    args = parser.parse_args()
    if args.verify:
        print(json.dumps(verify_videos(args.output) if args.decode else verify(args.output)))
        return
    if args.decode:
        parser.error('--decode requires --verify')
    if (not 1 <= args.max_transfer_mib <= 512
            or not all(1 <= n <= 30 for n in (args.train_per_sign, args.val_per_sign))
            or not 1 <= len(args.signs) <= 10 or len(set(args.signs)) != len(args.signs)
            or any(not re.fullmatch(r'[A-Za-z0-9_-]+', sign) for sign in args.signs)):
        parser.error('Use unique official sign names and bounded positive sample/transfer limits')
    root = args.output.resolve()
    root.parent.mkdir(parents=True, exist_ok=True)
    minimum_free = (8 * 1024**3) + args.max_transfer_mib * 1024**2
    if shutil.disk_usage(root.parent).free < minimum_free:
        parser.error('Insufficient space to preserve 8 GiB free plus the download budget')
    root.mkdir(mode=0o700, exist_ok=False)
    budget = Budget(args.max_transfer_mib * 1024**2)
    manifest = {'schema_version': 'neosignis.popsign-subset.v1',
                'acquired_at': datetime.now(timezone.utc).isoformat(), 'dataset': 'popsign_v1_0',
                'category': 'game', 'status': 'acquiring', 'published_license': 'CC BY 4.0',
                'license_url': 'https://creativecommons.org/licenses/by/4.0/', 'data_card_url': CARD,
                'publisher': 'Georgia Institute of Technology / Deaf Professional Arts Network',
                'selection': {'signs': args.signs, 'train_per_sign': args.train_per_sign,
                              'val_per_sign': args.val_per_sign, 'method': 'first eligible archive members'},
                'full_dataset_downloaded': False, 'whole_archive_hashes_verified': False,
                'signer_disjointness_verified': False, 'linguistic_review_completed': False,
                'public_signer_playback_rights_verified': False,
                'model_trained': False, 'sources': [], 'records': []}
    try:
        for split, count in [('train', args.train_per_sign), ('val', args.val_per_sign)]:
            for sign in args.signs:
                with ArchiveRanges(BASE + f'{split}/{sign}.tar', budget) as reader:
                    manifest['sources'].append(reader.source)
                    acquire_members(reader, root, sign, split, count, manifest['records'])
        manifest['status'] = 'selected_original_videos_downloaded'
    except Exception as exc:
        manifest['status'] = 'partial_acquisition'
        manifest['error'] = str(exc)
        raise
    finally:
        manifest['transfer'] = {'cap_bytes': budget.maximum, 'reserved_bytes': budget.reserved,
                                'received_bytes': budget.received, 'range_requests': budget.requests}
        (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        for split in ('train', 'val'):
            with (root / f'{split}.jsonl').open('w') as target:
                for record in manifest['records']:
                    if record['publisher_split'] == split:
                        target.write(json.dumps(record) + '\n')
    print(json.dumps(verify(root)), flush=True)


if __name__ == '__main__':
    main()
