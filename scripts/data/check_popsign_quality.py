"""Bounded full-video technical QA; does not certify ASL labels or body/hand framing."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import av
import numpy as np

from neosignis.training.popsign_data import file_hash, fitting_records, validate_partitions


def decode_check(path):
    times, small, dimensions = [], [], None
    digest = hashlib.sha256()
    with av.open(path, format='mov', options={'enable_drefs': '0'}) as video:
        if len(video.streams.video) != 1:
            raise ValueError('Expected exactly one video stream')
        stream = video.streams.video[0]
        stream.codec_context.thread_count = 1
        fps, audio = str(stream.average_rate), len(video.streams.audio)
        for count, frame in enumerate(video.decode(video=0), 1):
            if count > 900 or not (0 < frame.width <= 4096 and 0 < frame.height <= 4096):
                raise ValueError('Frame count/dimensions exceed decode bound')
            if dimensions is not None and dimensions != (frame.width, frame.height):
                raise ValueError('Changing frame dimensions')
            dimensions = frame.width, frame.height
            if frame.pts is None or frame.time_base is None:
                raise ValueError('Missing frame timing')
            stamp = float(frame.pts * frame.time_base)
            if not np.isfinite(stamp) or (times and (stamp <= times[-1] or stamp - times[0] > 30)):
                raise ValueError('Nonmonotonic, nonfinite or excessive frame timing')
            times.append(stamp)
            scale = min(96 / frame.width, 128 / frame.height)
            width, height = max(1, round(frame.width * scale)), max(1, round(frame.height * scale))
            resized = frame.reformat(width=width, height=height, format='rgb24').to_ndarray()
            image = np.full((128, 96, 3), 127, dtype=np.uint8)
            x, y = (96 - width) // 2, (128 - height) // 2
            image[y:y + height, x:x + width] = resized
            small.append(image)
            digest.update(image.tobytes())
    if len(times) < 3:
        raise ValueError('Too few frames')
    values = np.stack(small)
    gray = values.astype(np.float32).mean(axis=-1)
    deltas = np.diff(times)
    motion = float(np.abs(np.diff(gray, axis=0)).mean() / 255)
    dark = float((gray.mean(axis=(1, 2)) < 10).mean())
    flags = []
    duration = times[-1] - times[0]
    if duration < .5:
        flags.append('very_short_check_complete_sign')
    if max(deltas) > max(.2, 3 * float(np.median(deltas))):
        flags.append('large_timestamp_gap')
    if motion < .001:
        flags.append('very_low_pixel_motion')
    if dark > .1:
        flags.append('dark_frames')
    # A diagnostic candidate detector only; no person/hand tracking or semantic claim.
    selected = values[np.linspace(0, len(values) - 1, 8).round().astype(int)]
    tiny = selected[:, ::16, ::12].mean(axis=-1)
    bits = tiny[:, :, 1:] > tiny[:, :, :-1]
    fingerprint = np.packbits(bits.reshape(-1)).tobytes().hex()
    report = {'frames': len(times), 'width': dimensions[0], 'height': dimensions[1],
              'duration_s': duration, 'fps_metadata': fps, 'audio_streams_ignored': audio,
              'median_frame_interval_s': float(np.median(deltas)), 'max_frame_gap_s': float(max(deltas)),
              'pixel_motion': motion, 'dark_frame_fraction': dark, 'flags': flags,
              'decoded_thumbnail_sequence_sha256': digest.hexdigest(),
              'perceptual_fingerprint': fingerprint, 'hand_face_body_framing_verified': False}
    return report, selected[[1, 4, 6]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--fitting-only', action='store_true', help='Check train/val only; never open reserved test videos')
    args = parser.parse_args()
    root = args.data.resolve()
    manifest = json.loads((root / 'manifest.json').read_text())
    if manifest['status'] != 'selected_original_videos_downloaded':
        raise ValueError('Complete acquisition before quality checks')
    if manifest.get('schema_version') == 'neosignis.popsign-vocabulary.v1':
        if not args.fitting_only:
            parser.error('Vocabulary test reservations contain metadata only; use --fitting-only')
        from neosignis.training.popsign_vocabulary import checked_vocabulary_records
        fitting = checked_vocabulary_records(root)
    else:
        validate_partitions(manifest['records'])
        fitting = fitting_records(root, manifest)  # Lock must exist before any test technical inspection.
    records_to_check = fitting if args.fitting_only else manifest['records']
    checked, failed, strips = [], [], []
    review = root / 'review-train-val'
    review.mkdir(exist_ok=False)
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        Image = ImageDraw = None
    for record in records_to_check:
        try:
            path = root / record['path']
            if (path.is_symlink() or not path.resolve().is_relative_to(root)
                    or path.stat().st_size != record['bytes'] or file_hash(path) != record['sha256']):
                raise ValueError('Video identity changed')
            detail, samples = decode_check(path)
            checked.append({'id': record['id'], 'split': record['publisher_split'], 'label': record['label'],
                            'signer_id': record['signer_id'], **detail})
            # Test content stays out of the developer's qualitative review packet.
            if Image is not None and record['publisher_split'] != 'test':
                strip = Image.new('RGB', (300, 160), '#f4f6fa')
                for i, sample in enumerate(samples):
                    strip.paste(Image.fromarray(sample), (i * 100, 24))
                ImageDraw.Draw(strip).text((4, 5), f'{record["publisher_split"]} / {record["label"]} / {record["signer_id"]}', fill='#102040')
                strips.append(strip)
        except Exception as exc:
            failed.append({'id': record['id'], 'reason': str(exc)})
        print(json.dumps({'checked': len(checked), 'failed': len(failed), 'total': len(records_to_check)}), flush=True)
    near = []
    for i, row in enumerate(checked):
        for other in checked[i + 1:]:
            a, b = bytes.fromhex(row['perceptual_fingerprint']), bytes.fromhex(other['perceptual_fingerprint'])
            distance = sum((x ^ y).bit_count() for x, y in zip(a, b)) / (len(a) * 8)
            if distance <= .06:
                near.append({'ids': [row['id'], other['id']], 'hamming_fraction': distance,
                             'cross_split': row['split'] != other['split'],
                             'status': 'review_candidate_not_proven_duplicate'})
    if Image is not None:
        for start in range(0, len(strips), 12):
            sheet = Image.new('RGB', (900, 640), 'white')
            for n, strip in enumerate(strips[start:start + 12]):
                sheet.paste(strip, ((n % 3) * 300, (n // 3) * 160))
            sheet.save(review / f'contact-{start // 12 + 1:02}.jpg', quality=85)
    (review / 'review-template.jsonl').write_text(''.join(json.dumps({
        'id': r['id'], 'video': '../' + r['path'], 'publisher_label': r['label'],
        'meaning_matches': None, 'complete_sign_visible': None, 'framing_acceptable': None,
        'reviewer_reference': None, 'decision': 'pending', 'notes': ''}) + '\n'
        for r in manifest['records'] if r['publisher_split'] != 'test'))
    review_records = [json.loads(line) for line in (review / 'review-template.jsonl').read_text().splitlines()]
    (review / 'review.html').write_text('''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>PopSign training and validation review</title>
<style>body{font:17px system-ui;max-width:850px;margin:32px auto;padding:16px;background:#f6f8fc;color:#102040}video{display:block;max-height:480px;max-width:100%;margin:16px 0}select,textarea,button,input{font:inherit;padding:10px;max-width:100%;margin:8px 0}label{display:block}textarea{width:95%}</style>
<h1>Training and validation review</h1><p>Original videos, original timing. Test videos are excluded. A fluent ASL reviewer must check meaning; decoding and filenames do not certify it.</p>
<p>Review the full movement and whether the complete intended sign is visible. This source includes phone-held, one-handed signing; both hands are not assumed visible. Download notes before closing this page. Nothing is uploaded.</p>
<label>Recording <select id="clip"></select></label><video id="video" controls preload="none" playsinline muted></video>
<label>Meaning matches the publisher label <select id="meaning_matches"></select></label>
<label>Complete sign visible <select id="complete_sign_visible"></select></label>
<label>Framing acceptable <select id="framing_acceptable"></select></label>
<label>Reviewer reference/code <input id="reviewer_reference"></label><label>Notes <textarea id="notes"></textarea></label>
<button id="download">Download review notes</button><p>Pending entries stay pending; notes do not automatically approve training or change labels.</p>
<script>const records=''' + json.dumps(review_records) + ''';
const clip=document.getElementById('clip');let current=0;
for(const [i,r] of records.entries()){const o=document.createElement('option');o.value=i;o.textContent=r.id;clip.append(o)}
const fields=['meaning_matches','complete_sign_visible','framing_acceptable'];
for(const id of fields){const el=document.getElementById(id);for(const [value,text] of [['','Pending'],['true','Yes'],['false','No']]){const o=document.createElement('option');o.value=value;o.textContent=text;el.append(o)}}
function save(){const r=records[current];for(const id of fields){const v=document.getElementById(id).value;r[id]=v===''?null:v==='true'}for(const id of ['reviewer_reference','notes'])r[id]=document.getElementById(id).value||null;}
function show(){const r=records[current];document.getElementById('video').src=r.video;for(const id of fields)document.getElementById(id).value=r[id]===null?'':String(r[id]);for(const id of ['reviewer_reference','notes'])document.getElementById(id).value=r[id]||'';}
clip.onchange=()=>{save();current=Number(clip.value);show()};document.getElementById('download').onclick=()=>{save();const u=URL.createObjectURL(new Blob([records.map(r=>JSON.stringify(r)).join('\\n')+'\\n'],{type:'application/x-ndjson'}));const a=document.createElement('a');a.href=u;a.download='popsign-train-val-review.jsonl';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)};show();</script></html>''')
    report = {'schema_version': 'neosignis.popsign-technical-quality.v1',
              'dataset_manifest_sha256': file_hash(root / 'manifest.json'),
              'status': 'technical_checks_passed_review_pending' if not failed else 'technical_failures',
              'records_checked': len(checked), 'failures': failed, 'records': checked,
              'scope': 'train_val_only' if args.fitting_only else 'all_partitions_technical_only',
              'test_video_files_opened': 0 if args.fitting_only else sum(r['publisher_split'] == 'test' for r in records_to_check),
              'counts': dict(Counter(r['publisher_split'] for r in manifest['records'])),
              'exact_byte_duplicates': 0,
              'repeated_decoded_thumbnail_hashes': [k for k, n in Counter(r['decoded_thumbnail_sequence_sha256'] for r in checked).items() if n > 1],
              'near_duplicate_candidates': near,
              'publisher_id_split_overlap': False, 'signer_identity_independently_verified': False,
              'linguistic_review_completed': False, 'framing_review_completed': False,
              'test_model_evaluation_performed': False, 'test_visual_review_packet_created': False,
              'interpretation': 'Decoded frames/timing and publisher label/ID consistency checked. Pixel checks cannot establish hand/face framing, correctness of ASL, or calibrated model quality.'}
    (root / 'quality-report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: report[k] for k in ('status', 'records_checked', 'counts')}), flush=True)
    if failed:
        raise SystemExit('Technical failures must be addressed before training')


if __name__ == '__main__':
    main()
