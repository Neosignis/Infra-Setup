"""Bounded CPU experiment primitives, isolated from the call recognition backend."""
import json
from pathlib import Path
import time

import numpy as np
import torch

from .classification_metrics import classification_metrics
from .popsign_data import file_hash
from .popsign_model import FRAMES, make_model

FAMILY = 'popsign_vocabulary_controlled_v1'


def feature_batch(images, indices, representation='rgb'):
    values = np.asarray(images[indices])
    if (values.dtype != np.uint8 or values.ndim != 5 or values.shape[1] != FRAMES
            or values.shape[-1] != 3 or values.shape[2] != values.shape[3]):
        raise ValueError('Expected complete sampled RGB clips')
    tensor = torch.from_numpy(values.copy()).float().movedim(-1, -3) / 127.5 - 1
    if representation == 'temporal_difference':
        tensor = torch.cat((torch.zeros_like(tensor[:, :1]), tensor[:, 1:] - tensor[:, :-1]), dim=1) / 2
    elif representation != 'rgb':
        raise ValueError('Unsupported input representation')
    return tensor


def evaluate(model, images, targets, indices, labels, representation='rgb'):
    model.eval()
    outputs = []
    with torch.inference_mode():
        for start in range(0, len(indices), 6):
            outputs.append(model(feature_batch(images, indices[start:start + 6], representation)))
    logits = torch.cat(outputs)
    if not torch.isfinite(logits).all():
        raise ValueError('Nonfinite evaluation output')
    y = targets[indices]
    result = classification_metrics(y.tolist(), logits.argmax(-1).tolist(), labels)
    scores = logits.softmax(-1).max(-1).values
    result.update(cross_entropy=float(torch.nn.functional.cross_entropy(logits, y)),
                  softmax_max_mean_uncalibrated=float(scores.mean()))
    return result


def load_checkpoint(root):
    root = Path(root)
    config = json.loads((root / 'model.json').read_text())
    labels = config.get('labels', [])
    if (config.get('model_family') != FAMILY or config.get('frames') != FRAMES
            or config.get('side') not in (64, 128)
            or config.get('representation') not in ('rgb', 'temporal_difference')
            or not isinstance(labels, list) or not 2 <= len(labels) <= 250
            or any(not isinstance(x, str) for x in labels) or len(set(labels)) != len(labels)
            or config.get('initialization') != 'random_no_pretrained_weights'
            or config.get('training_dataset') != 'popsign_v1_0'
            or config.get('pretrained_dependencies') != []
            or file_hash(root / 'model.pt') != config.get('checkpoint_sha256')):
        raise ValueError('Expected a pinned controlled vocabulary checkpoint')
    model = make_model(label_count=len(labels))
    model.load_state_dict(torch.load(root / 'model.pt', map_location='cpu', weights_only=True), strict=True)
    return model.eval(), config


def latency(model, images, sample_index, representation, repetitions=30):
    model.eval()
    x = feature_batch(images, [sample_index], representation)
    with torch.inference_mode():
        for _ in range(5):
            model(x)
        times = []
        for _ in range(repetitions):
            t = time.perf_counter()
            model(x)
            times.append((time.perf_counter() - t) * 1000)
    return {'device': 'cpu', 'batch_size': 1, 'warmups': 5, 'repetitions': repetitions,
            'median_ms': float(np.median(times)), 'p95_ms': float(np.percentile(times, 95)),
            'scope': 'model_only_on_preprocessed_training_clip_not_camera_or_network'}
