"""Fit a small isolated-sign RGB classifier from random weights using PopSign only."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import resource
import sys
import time

import numpy as np
import torch

from neosignis.training.popsign_model import (
    FAMILY, LABELS, FRAMES, SIDE, checked_records, decode_rgb, load_checkpoint,
    make_model, sha256, tensorize,
)


def evaluate(model, inputs, targets, labels=LABELS):
    from neosignis.training.classification_metrics import classification_metrics
    model.eval()
    with torch.inference_mode():
        # Bound evaluation memory too: a whole-corpus forward is unnecessary.
        logits = torch.cat([model(batch) for batch in inputs.split(6)])
        if not torch.isfinite(logits).all():
            raise ValueError('Nonfinite evaluation logits')
        predictions = logits.argmax(-1)
        return {**classification_metrics(targets.tolist(), predictions.tolist(), labels),
                'cross_entropy': float(torch.nn.functional.cross_entropy(logits, targets)),
                'softmax_max_mean_uncalibrated': float(logits.softmax(-1).max(-1).values.mean())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path('data/local/popsign-training-pilot-2026-11-21'))
    parser.add_argument('--output', type=Path, default=Path('data/local/models/popsign-pilot'))
    parser.add_argument('--epochs', type=int, default=30)
    parser.add_argument('--review-record', type=Path)
    parser.add_argument('--vocabulary', action='store_true',
                        help='Use the versioned multiword loader and a separate checkpoint family; never enables call recognition')
    parser.add_argument('--max-clips', type=int, default=256, help='Explicit in-memory train/val ceiling, up to 512; test is always excluded')
    parser.add_argument('--deterministic', action='store_true', help='Require deterministic PyTorch operations on this runtime')
    args = parser.parse_args()
    if not 1 <= args.epochs <= 100:
        parser.error('Use 1 to 100 epochs for this small CPU pilot')
    labels, family, checkpoint_loader = LABELS, FAMILY, load_checkpoint
    if args.vocabulary:
        from neosignis.training.popsign_vocabulary import (
            MODEL_FAMILY, checked_vocabulary_records, load_vocabulary_checkpoint,
        )
        records = checked_vocabulary_records(args.data)
        labels = tuple(json.loads((args.data / 'manifest.json').read_text())['labels'])
        family, checkpoint_loader = MODEL_FAMILY, load_vocabulary_checkpoint
    else:
        records = checked_records(args.data)
    review = None
    if args.review_record:
        review = json.loads(args.review_record.read_text())
        if (review.get('dataset_manifest_sha256') != sha256(args.data / 'manifest.json')
                or review.get('status') != 'user_confirmed_correct_for_experiment'):
            parser.error('Review confirmation does not match this dataset manifest')
    if not 1 <= args.max_clips <= 512:
        parser.error('Use a train/validation ceiling between 1 and 512 clips')
    if len(records) > args.max_clips:
        parser.error(f'This CPU pilot is bounded to {args.max_clips} train/validation videos; use --max-clips up to 512 explicitly. Test videos are excluded')
    if args.output.resolve().is_relative_to(args.data.resolve()):
        parser.error('Keep generated models outside the source dataset')
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(2)
    seed = 20261123
    torch.manual_seed(seed)
    np.random.seed(seed)
    if args.deterministic:
        torch.use_deterministic_algorithms(True)
    started = time.monotonic()
    images, timing = [], []
    for index, record in enumerate(records, 1):
        values, details = decode_rgb((args.data / record['path']).read_bytes(), allow_audio=True)
        images.append(values)
        timing.append({'id': record['id'], **details})
        print(json.dumps({'prepared': index, 'total': len(records)}), flush=True)
    images = np.stack(images)
    np.savez_compressed(args.output / 'rgb-cache.npz', frames=images)
    inputs = tensorize(images)
    targets = torch.tensor([labels.index(r['label']) for r in records], dtype=torch.long)
    fitting = torch.tensor([i for i, r in enumerate(records) if r['publisher_split'] == 'train'])
    development = torch.tensor([i for i, r in enumerate(records) if r['publisher_split'] == 'val'])
    x, y, vx, vy = inputs[fitting], targets[fitting], inputs[development], targets[development]
    model = make_model(label_count=len(labels))
    before = {'train': evaluate(model, x, y, labels), 'validation': evaluate(model, vx, vy, labels)}
    optimizer = torch.optim.AdamW(model.parameters(), lr=.003, weight_decay=.001)
    history = []
    initial = {key: value.clone() for key, value in model.state_dict().items()}
    for epoch in range(1, args.epochs + 1):
        model.train()
        order = torch.randperm(len(x))
        for indices in order.split(6):
            optimizer.zero_grad(set_to_none=True)
            loss = torch.nn.functional.cross_entropy(model(x[indices]), y[indices])
            if not torch.isfinite(loss):
                raise ValueError('Nonfinite training loss')
            loss.backward()
            optimizer.step()
        score = evaluate(model, x, y, labels)
        history.append({'epoch': epoch, 'training_cross_entropy': score['cross_entropy'],
                        'training_accuracy': score['accuracy']})
        if epoch == 1 or epoch % 5 == 0:
            print(json.dumps(history[-1]), flush=True)
    after = {'train': evaluate(model, x, y, labels), 'validation': evaluate(model, vx, vy, labels)}
    model.eval()
    torch.save(model.state_dict(), args.output / 'model.pt')
    counts = Counter(int(i) for i in y)
    majority = max(counts, key=counts.get)
    majority_accuracy = float((vy == majority).float().mean())
    config = {'model_family': family, 'labels': list(labels), 'architecture': 'small_2d_cnn_then_gru',
              'initialization': 'random_no_pretrained_weights', 'pretrained_dependencies': [],
              'training_dataset': 'popsign_v1_0', 'published_dataset_license': 'CC BY 4.0',
              'dataset_manifest_sha256': sha256(args.data / 'manifest.json'),
              'checkpoint_sha256': sha256(args.output / 'model.pt'),
              'frames': FRAMES, 'side': SIDE, 'seed': seed, 'epochs': args.epochs,
              'optimizer': {'name': 'AdamW', 'learning_rate': .003, 'weight_decay': .001},
              'quality_validated': False, 'confidence_calibrated': False,
              'pilot_validation_gate_passed': after['validation']['accuracy'] > majority_accuracy,
              'sentence_translation_supported': False}
    (args.output / 'model.json').write_text(json.dumps(config, indent=2) + '\n')
    restored, _ = checkpoint_loader(args.output)
    roundtrip = evaluate(restored, vx, vy, labels)
    if roundtrip['predictions'] != after['validation']['predictions']:
        raise ValueError('Restored checkpoint predictions changed')
    report = {'status': 'popsign_only_scratch_training_completed',
              'trained_at': datetime.now(timezone.utc).isoformat(), 'device': 'cpu',
              'torch_version': str(torch.__version__), 'model': config,
              'training_examples': len(x), 'validation_examples': len(vx),
              'trainable_parameters': sum(p.numel() for p in model.parameters()),
              'changed_parameter_tensors': sum(not torch.equal(value, initial[key])
                                               for key, value in model.state_dict().items()),
              'before': before, 'after': after, 'history': history,
              'majority_baseline_validation_accuracy': majority_accuracy,
              'validation_used_for_fitting_or_checkpoint_selection': False,
              'checkpoint_roundtrip_passed': True,
              'checkpoint_bytes': (args.output / 'model.pt').stat().st_size,
              'elapsed_s': round(time.monotonic() - started, 2),
              'publisher_id_disjointness_verified': args.vocabulary,
              'signer_disjointness_verified': False, 'linguistic_review_completed': False,
              'real_time_camera_validated': False, 'production_promotion': False,
              'review_confirmation': review,
              'test_examples_used': 0,
              'command': list(sys.argv), 'python_version': sys.version, 'platform': platform.platform(),
              'numpy_version': np.__version__, 'deterministic_algorithms': torch.are_deterministic_algorithms_enabled(),
              'peak_process_rss_bytes': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024),
              'evaluation_batch_size': 6,
              'training_source_sha256': sha256(Path(__file__)),
              'model_source_sha256': sha256(Path(__file__).resolve().parents[2] / 'src/neosignis/training/popsign_model.py'),
              'input_timing': timing,
              'training_ids': [records[int(i)]['id'] for i in fitting],
              'validation_ids': [records[int(i)]['id'] for i in development],
              'limitations': [f'{len(labels)} isolated signs, not sentence translation.',
                              'Small pilot; reserved test videos are not evaluated by this training script.',
                              'Small 64x64 RGB inputs lose hand detail and can learn backgrounds.',
                              'Unknown people and unsupported signs may receive wrong high scores.',
                              'No MediaPipe, RTMPose, UniSign or How2Sign weights/data were loaded.']}
    (args.output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({key: report[key] for key in ('status', 'training_examples', 'validation_examples',
                                                  'trainable_parameters', 'elapsed_s')}, indent=2))
    print(json.dumps({'validation': after['validation'], 'before_validation': before['validation']}))


if __name__ == '__main__':
    main()
