"""Small isolated-sign RGB experiment. No pretrained model or pose weights.

Uniform sampling spans the whole clip. This is not continuous-ASL translation,
signer detection, or a calibrated rejection model for arbitrary signing.
"""
import hashlib
import io
import json
from pathlib import Path
import time

import numpy as np

from .activity import apply_output_policy

FAMILY = 'popsign_rgb_pilot_v1'
LABELS = ('hello', 'yes', 'no')
FRAMES, SIDE = 16, 64


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def decode_rgb(payload, mime='video/mp4', *, allow_audio=False, max_duration_s=30, side=SIDE):
    import av
    if type(side) is not int or not 32 <= side <= 192:
        raise ValueError('Expected an RGB side between 32 and 192 pixels')
    if not 0 < len(payload) <= 16 * 1024**2:
        raise ValueError('Video size exceeds the local bound')
    formats = {'video/mp4': 'mov', 'video/webm': 'matroska'}
    if mime not in formats:
        raise ValueError('Unsupported video format')
    images, times = [], []
    with av.open(io.BytesIO(payload), format=formats[mime], options={'enable_drefs': '0'}) as video:
        if len(video.streams.video) != 1 or (len(video.streams.audio) and not allow_audio):
            raise ValueError('Expected a single video stream without audio')
        video.streams.video[0].codec_context.thread_count = 1
        dimensions = None
        for count, frame in enumerate(video.decode(video=0), 1):
            if count > 1800 or not (0 < frame.width <= 4096 and 0 < frame.height <= 4096):
                raise ValueError('Video exceeds decoding bounds')
            if dimensions is not None and dimensions != (frame.width, frame.height):
                raise ValueError('Frame dimensions changed')
            dimensions = frame.width, frame.height
            if frame.pts is None or frame.time_base is None:
                raise ValueError('Source frame lacks timing')
            stamp = float(frame.pts * frame.time_base)
            if times and (stamp <= times[-1] or stamp - times[0] > max_duration_s):
                raise ValueError('Invalid or excessive video timing')
            times.append(stamp)
            scale = side / max(frame.width, frame.height)
            width, height = max(1, round(frame.width * scale)), max(1, round(frame.height * scale))
            image = frame.reformat(width=width, height=height, format='rgb24').to_ndarray()
            canvas = np.full((side, side, 3), 127, dtype=np.uint8)
            x, y = (side - width) // 2, (side - height) // 2
            canvas[y:y + height, x:x + width] = image
            images.append(canvas)
    if len(images) < 3:
        raise ValueError('Too few video frames')
    indices = np.linspace(0, len(images) - 1, FRAMES).round().astype(int)
    selected = np.stack([images[i] for i in indices])
    motion = float(np.abs(np.diff(selected.astype(np.float32), axis=0)).mean() / 255)
    return selected, {'source_frames': len(images), 'sampled_frame_indices': indices.tolist(),
                      'duration_ms': (times[-1] - times[0]) * 1000, 'pixel_motion': motion}


def tensorize(images):
    import torch
    values = np.asarray(images)
    if values.shape[-4:] != (FRAMES, SIDE, SIDE, 3) or values.dtype != np.uint8:
        raise ValueError('Expected the pinned RGB frame schema')
    tensor = torch.from_numpy(values.copy()).float() / 127.5 - 1
    return tensor.movedim(-1, -3)


def make_model(*, label_count=len(LABELS)):
    import torch
    from torch import nn
    if type(label_count) is not int or not 2 <= label_count <= 250:
        raise ValueError('Expected between 2 and 250 label outputs')

    class RGBSequenceClassifier(nn.Module):
        def __init__(self):
            super().__init__()
            self.encoder = nn.Sequential(
                nn.Conv2d(3, 12, 5, stride=2, padding=2), nn.ReLU(),
                nn.Conv2d(12, 24, 3, stride=2, padding=1), nn.ReLU(),
                nn.Conv2d(24, 32, 3, stride=2, padding=1), nn.ReLU(),
                nn.AdaptiveAvgPool2d((3, 3)), nn.Flatten(), nn.Linear(288, 48), nn.ReLU())
            self.temporal = nn.GRU(48, 48, batch_first=True)
            self.classifier = nn.Linear(48, label_count)

        def forward(self, clips):
            batch, frames, channels, height, width = clips.shape
            features = self.encoder(clips.reshape(batch * frames, channels, height, width))
            sequence, _ = self.temporal(features.reshape(batch, frames, -1))
            return self.classifier(sequence[:, -1])

    return RGBSequenceClassifier()


def checked_records(root):
    root = Path(root).resolve()
    manifest = json.loads((root / 'manifest.json').read_text())
    if (manifest.get('dataset') != 'popsign_v1_0' or manifest.get('category') != 'game'
            or manifest.get('published_license') != 'CC BY 4.0'
            or manifest.get('status') != 'selected_original_videos_downloaded'):
        raise ValueError('Expected the completed, licensed PopSign acquisition')
    inputs = manifest['records']
    if manifest.get('schema_version') == 'neosignis.popsign-expanded.v1':
        from .popsign_data import fitting_records
        inputs = fitting_records(root, manifest)
    records, ids, hashes = [], set(), {'train': set(), 'val': set()}
    for record in inputs:
        path = root / record['path']
        split, label = record['publisher_split'], record['label']
        if (split not in hashes or label not in LABELS or record['id'] in ids
                or not record['id'].startswith('popsign-v1-') or path.is_symlink()
                or not path.resolve().is_relative_to(root) or path.stat().st_size != record['bytes']
                or sha256(path) != record['sha256']):
            raise ValueError('Invalid or changed PopSign training input')
        ids.add(record['id'])
        hashes[split].add(record['sha256'])
        records.append(record)
    if hashes['train'] & hashes['val']:
        raise ValueError('Exact videos overlap fitting and validation')
    for split in hashes:
        if {r['label'] for r in records if r['publisher_split'] == split} != set(LABELS):
            raise ValueError('Both partitions must cover all three pilot labels')
    return records


def load_checkpoint(root):
    import torch
    root = Path(root)
    config = json.loads((root / 'model.json').read_text())
    if (config.get('model_family') != FAMILY or config.get('labels') != list(LABELS)
            or config.get('initialization') != 'random_no_pretrained_weights'
            or config.get('training_dataset') != 'popsign_v1_0'
            or config.get('pretrained_dependencies') != []
            or sha256(root / 'model.pt') != config.get('checkpoint_sha256')):
        raise ValueError('Expected a verified PopSign-only scratch checkpoint')
    model = make_model()
    model.load_state_dict(torch.load(root / 'model.pt', map_location='cpu', weights_only=True), strict=True)
    return model.eval(), config


class PopSignBackend:
    def __init__(self, root):
        self.root, self.model = Path(root), None

    def available(self):
        try:
            config = json.loads((self.root / 'model.json').read_text())
            return (config.get('model_family') == FAMILY and config.get('labels') == list(LABELS)
                    and config.get('initialization') == 'random_no_pretrained_weights'
                    and config.get('training_dataset') == 'popsign_v1_0'
                    and config.get('pretrained_dependencies') == []
                    and config.get('pilot_validation_gate_passed') is True
                    and sha256(self.root / 'model.pt') == config.get('checkpoint_sha256'))
        except (OSError, ValueError):
            return False

    def availability_reason(self):
        try:
            config = json.loads((self.root / 'model.json').read_text())
            if config.get('model_family') == FAMILY and config.get('pilot_validation_gate_passed') is False:
                return 'pilot_validation_failed'
        except (OSError, ValueError):
            pass
        return None if self.available() else 'model_unavailable'

    def analyze(self, payload, mime, progress, *, max_duration_s=30):
        import torch
        started = time.monotonic()
        progress('detecting')
        images, details = decode_rgb(payload, mime, max_duration_s=max_duration_s)
        detection = {'usable': True, 'segments': []}
        if details['duration_ms'] < 300:
            detection.update(usable=False, reason='too_short')
        elif details['duration_ms'] >= 29500:
            detection.update(usable=False, reason='unfinished_message')
        elif details['pixel_motion'] < .003:
            detection.update(usable=False, reason='no_clear_activity')
        if not detection['usable']:
            return apply_output_policy('', detection) | {'elapsed_s': time.monotonic() - started}
        if self.model is None:
            progress('loading_model')
            self.model, _ = load_checkpoint(self.root)
        torch.set_num_threads(2)
        progress('translating')
        with torch.inference_mode():
            scores = self.model(tensorize(images)[None]).softmax(-1)[0]
        # Engineering withholding rule, NOT calibrated semantic confidence or OOD detection.
        label = LABELS[int(scores.argmax())] if float(scores.max()) >= .7 else ''
        return apply_output_policy(label.capitalize() + '.' if label else '', detection) | {
            'elapsed_s': round(time.monotonic() - started, 3)}
