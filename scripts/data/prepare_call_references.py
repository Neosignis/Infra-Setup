"""Prepare/verify exactly three attributed training references; never open test videos.

Run with .venv-ml/bin/python. Existing videos are verified, not overwritten.
All decoded RGB frames and rational timestamps must equal the original source.
"""
import hashlib
import json
from pathlib import Path
import sys

import av

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from neosignis.call_language import sha


def frames(path):
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.codec_context.thread_count = 1
        for frame in container.decode(stream):
            yield (str(frame.pts * frame.time_base), frame.width, frame.height,
                   hashlib.sha256(frame.to_ndarray(format='rgb24').tobytes()).hexdigest())


def main():
    source_root = ROOT / 'data/local/popsign-expanded-2026-11-23'
    catalog_path = ROOT / 'ml/data/popsign-call-reference-catalog-2026-11-24.json'
    catalog = json.loads(catalog_path.read_text())
    manifest_path = source_root / 'manifest.json'
    if sha(manifest_path) != catalog['dataset_manifest_sha256']:
        raise ValueError('Dataset identity changed')
    records = {r['id']: r for r in json.loads(manifest_path.read_text())['records']}
    destination = ROOT / 'data/local/call-language'
    destination.mkdir(parents=True, exist_ok=True)
    checks = []
    for asset in catalog['assets']:
        record = records[asset['source_record_id']]
        source, target = source_root / record['path'], destination / asset['path']
        if record['publisher_split'] != 'train' or asset['source_partition'] != 'train':
            raise ValueError('References must come exclusively from training')
        if source.is_symlink() or sha(source) != asset['source_video_sha256'] or sha(source) != record['sha256']:
            raise ValueError('Source identity changed')
        if not target.exists():
            temporary = target.with_suffix('.partial.mp4')
            try:
                with av.open(str(source)) as video, av.open(str(temporary), 'w', options={'movflags': 'faststart'}) as output:
                    original = video.streams.video[0]
                    copied = output.add_stream_from_template(original)
                    for packet in video.demux(original):
                        if packet.dts is not None:
                            packet.stream = copied
                            output.mux(packet)
                if sha(temporary) != asset['sha256']:
                    raise ValueError('Remux bytes differ from pinned reference; review before updating the catalog')
                temporary.rename(target)
            finally:
                temporary.unlink(missing_ok=True)
        if target.is_symlink() or sha(target) != asset['sha256']:
            raise ValueError('Reference identity changed')
        with av.open(str(target)) as video:
            if len(video.streams.video) != 1 or video.streams.audio:
                raise ValueError('References must be video-only')
        original_frames, reference_frames = list(frames(source)), list(frames(target))
        if not original_frames or original_frames != reference_frames:
            raise ValueError('Decoded frames/timestamps changed')
        checks.append({'label': asset['label'], 'source_partition': 'train', 'frames_verified': len(original_frames),
                       'sha256': asset['sha256'], 'audio_streams': 0, 'decoded_frames_and_timestamps_equal': True})
    (destination / 'catalog.json').write_bytes(catalog_path.read_bytes())
    report = {'catalog_sha256': sha(catalog_path), 'test_examples_used': 0, 'checks': checks}
    (destination / 'verification.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
