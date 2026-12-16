"""Three fixed local experiments; immutable source splits and no final test use."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import importlib.metadata
import inspect
import json
from pathlib import Path
import platform
import resource
import shutil
import subprocess
import sys
import time

import av
import numpy as np
import torch

from neosignis.training.classification_metrics import classification_metrics
from neosignis.training.popsign_data import file_hash
from neosignis.training.popsign_model import FRAMES, decode_rgb, make_model
from neosignis.training.popsign_vocabulary import checked_vocabulary_records, load_vocabulary_checkpoint
from neosignis.training.vocabulary_experiment import FAMILY, evaluate, feature_batch, latency, load_checkpoint

SEED = 20261123


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.partial')
    temp.write_text(json.dumps(value, indent=2) + '\n')
    temp.replace(path)


def audit(root, records):
    manifest = json.loads((root / 'manifest.json').read_text())
    qa = json.loads((root / 'quality-report.json').read_text())
    pinned = json.loads(Path('docs/data/popsign-vocabulary-15-2026-11-25.json').read_text())
    if (file_hash(root / 'manifest.json') != pinned['dataset_manifest_sha256']
            or file_hash(root / 'quality-report.json') != pinned['quality_report_sha256']
            or qa['dataset_manifest_sha256'] != pinned['dataset_manifest_sha256']
            or qa['status'] != 'technical_checks_passed_review_pending'
            or qa['failures'] or {r['id'] for r in records} != {r['id'] for r in qa['records']}):
        raise ValueError('Restored dataset or prior full-decode evidence differs from the pinned source')
    lock = json.loads((root / 'test-metadata-lock.json').read_text())
    ids = {split: sorted({r['signer_id'] for r in records if r['publisher_split'] == split}) for split in ('train', 'val')}
    ids['test_metadata_only'] = sorted({r['signer_id'] for r in lock['reserved_records']})
    groups = {s: {r['recording_group'] for r in records if r['publisher_split'] == s} for s in ('train', 'val')}
    if groups['train'] & groups['val']:
        raise ValueError('Recording groups overlap fitting and validation')
    return {'status': 'restored_bytes_and_pinned_full_decode_evidence_verified',
            'dataset_manifest_sha256': file_hash(root / 'manifest.json'),
            'test_metadata_lock_sha256': file_hash(root / 'test-metadata-lock.json'),
            'quality_report_sha256': file_hash(root / 'quality-report.json'),
            'counts': dict(Counter(r['publisher_split'] for r in records)),
            'counts_by_label': {s: dict(Counter(r['label'] for r in records if r['publisher_split'] == s)) for s in ('train', 'val')},
            'publisher_ids': ids, 'publisher_id_and_recording_group_overlap': False,
            'exact_byte_duplicates': 0, 'near_duplicate_candidates': qa['near_duplicate_candidates'],
            'original_decoded_frames': sum(r['frames'] for r in qa['records']),
            'test_video_bodies_available': False, 'reserved_test_filenames': len(lock['reserved_records']),
            'linguistic_review_completed': False, 'framing_review_completed': False,
            'biological_signer_identity_independently_verified': False,
            'full_decoding_repeated_by_each_input_cache_before_any_fitting': True}


def prepare_cache(root, output, records, side):
    output.mkdir(exist_ok=True)
    path, index = output / 'frames.npy', output / 'cache.json'
    contract = {'dataset_manifest_sha256': file_hash(root / 'manifest.json'), 'ids': [r['id'] for r in records],
                'side': side, 'frames': FRAMES, 'dtype': 'uint8', 'numpy': np.__version__, 'av': av.__version__,
                'decoder_source_sha256': __import__('hashlib').sha256(inspect.getsource(decode_rgb).encode()).hexdigest()}
    if index.exists():
        saved = json.loads(index.read_text())
        if saved['contract'] != contract or file_hash(path) != saved['cache_sha256']:
            raise ValueError('Existing cache differs; do not overwrite experiment inputs')
        return np.load(path, mmap_mode='r', allow_pickle=False)
    if path.exists():
        raise ValueError('Incomplete cache exists; preserve and inspect it before retrying')
    images = np.lib.format.open_memmap(path, mode='w+', dtype=np.uint8, shape=(len(records), FRAMES, side, side, 3))
    timing = []
    for i, r in enumerate(records):
        t = time.perf_counter()
        values, detail = decode_rgb((root / r['path']).read_bytes(), allow_audio=True, side=side)
        images[i] = values
        timing.append({'id': r['id'], **detail, 'decode_preprocess_s': time.perf_counter() - t})
        if (i + 1) % 10 == 0:
            images.flush()
            print(json.dumps({'cache_side': side, 'decoded': i + 1, 'total': len(records)}), flush=True)
    images.flush()
    write(index, {'contract': contract, 'cache_sha256': file_hash(path), 'input_timing': timing})
    return images


def smoke(root, records, labels, output):
    torch.manual_seed(SEED)
    chosen = [r for r in records if r['publisher_split'] == 'train'][:6]
    values = np.stack([decode_rgb((root / r['path']).read_bytes(), allow_audio=True)[0] for r in chosen])
    model = make_model(label_count=len(labels))
    x = feature_batch(values, list(range(len(chosen))))
    y = torch.tensor([labels.index(r['label']) for r in chosen])
    opt = torch.optim.AdamW(model.parameters(), lr=.003, weight_decay=.001)
    before = model.classifier.weight.detach().clone()
    loss = torch.nn.functional.cross_entropy(model(x), y)
    loss.backward()
    if not torch.isfinite(loss) or not all(p.grad is not None and torch.isfinite(p.grad).all() for p in model.parameters()):
        raise ValueError('Real-clip smoke gradients failed')
    opt.step()
    if torch.equal(before, model.classifier.weight):
        raise ValueError('Real-clip smoke weights did not update')
    output.mkdir(exist_ok=False)
    torch.save(model.state_dict(), output / 'model.pt')
    config = {'model_family': 'popsign_rgb_vocabulary_v1', 'labels': labels, 'frames': 16, 'side': 64,
              'initialization': 'random_no_pretrained_weights', 'training_dataset': 'popsign_v1_0',
              'pretrained_dependencies': [], 'checkpoint_sha256': file_hash(output / 'model.pt'),
              'quality_validated': False, 'confidence_calibrated': False}
    write(output / 'model.json', config)
    restored, _ = load_vocabulary_checkpoint(output)
    with torch.inference_mode():
        torch.testing.assert_close(restored(x), model.eval()(x), rtol=1e-6, atol=1e-6)
    write(output / 'smoke.json', {'status': 'real_training_only_smoke_passed', 'loss': float(loss.detach()),
                                'training_ids': [r['id'] for r in chosen], 'validation_or_test_used': False,
                                'checkpoint_roundtrip_passed': True, 'not_a_model_selection_experiment': True})


def train_variant(images, records, labels, root, output, representation, epochs):
    if output.exists():
        raise ValueError('Experiment output already exists; never overwrite a training run')
    output.mkdir()
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    torch.use_deterministic_algorithms(True)
    t = time.perf_counter()
    targets = torch.tensor([labels.index(r['label']) for r in records])
    fitting = [i for i, r in enumerate(records) if r['publisher_split'] == 'train']
    validation = [i for i, r in enumerate(records) if r['publisher_split'] == 'val']
    model = make_model(label_count=len(labels))
    initial = {k: v.clone() for k, v in model.state_dict().items()}
    before = {s: evaluate(model, images, targets, indices, labels, representation)
              for s, indices in [('train', fitting), ('validation', validation)]}
    opt = torch.optim.AdamW(model.parameters(), lr=.003, weight_decay=.001)
    history = []
    for epoch in range(1, epochs + 1):
        model.train()
        order = torch.randperm(len(fitting))
        for batch in order.split(6):
            indices = [fitting[int(i)] for i in batch]
            opt.zero_grad(set_to_none=True)
            loss = torch.nn.functional.cross_entropy(model(feature_batch(images, indices, representation)), targets[indices])
            if not torch.isfinite(loss):
                raise ValueError('Nonfinite training loss')
            loss.backward()
            opt.step()
        if epoch == 1 or epoch % 5 == 0 or epoch == epochs:
            score = evaluate(model, images, targets, fitting, labels, representation)
            row = {'epoch': epoch, 'training_cross_entropy': score['cross_entropy'], 'training_accuracy': score['accuracy']}
            history.append(row)
            print(json.dumps({'experiment': output.name, **row}), flush=True)
    after = {s: evaluate(model, images, targets, indices, labels, representation)
             for s, indices in [('train', fitting), ('validation', validation)]}
    torch.save(model.state_dict(), output / 'model.pt')
    config = {'model_family': FAMILY, 'architecture': 'small_2d_cnn_then_gru', 'labels': labels,
              'frames': FRAMES, 'side': 128, 'representation': representation,
              'initialization': 'random_no_pretrained_weights', 'pretrained_dependencies': [],
              'training_dataset': 'popsign_v1_0', 'published_dataset_license': 'CC BY 4.0',
              'dataset_manifest_sha256': file_hash(root / 'manifest.json'), 'checkpoint_sha256': file_hash(output / 'model.pt'),
              'seed': SEED, 'epochs': epochs, 'quality_validated': False, 'confidence_calibrated': False,
              'optimizer': {'name': 'AdamW', 'learning_rate': .003, 'weight_decay': .001},
              'sentence_translation_supported': False, 'experimental_only': True}
    write(output / 'model.json', config)
    restored, _ = load_checkpoint(output)
    repeated = evaluate(restored, images, targets, validation, labels, representation)
    if repeated['predictions'] != after['validation']['predictions']:
        raise ValueError('Restored checkpoint predictions changed')
    report = {'status': 'training_completed_experimental_only', 'trained_at': datetime.now(timezone.utc).isoformat(),
              'model': config, 'device': 'cpu', 'threads': 2, 'torch_version': str(torch.__version__),
              'training_examples': len(fitting), 'validation_examples': len(validation),
              'trainable_parameters': sum(p.numel() for p in model.parameters()),
              'changed_parameter_tensors': sum(not torch.equal(v, initial[k]) for k, v in model.state_dict().items()),
              'before': before, 'after': after, 'history': history, 'checkpoint_roundtrip_passed': True,
              'test_examples_used': 0, 'epoch_selection': 'fixed_final_epoch',
              'validation_used_for_fitting_or_checkpoint_selection': False,
              'validation_used_for_comparison_between_configurations': True,
              'training_ids': [records[i]['id'] for i in fitting], 'validation_ids': [records[i]['id'] for i in validation],
              'elapsed_s': time.perf_counter() - t,
              'peak_process_rss_bytes': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024),
              'peak_memory_scope': 'cumulative_parent_process_including_cache_preparation',
              'linguistic_review_completed': False, 'real_time_camera_validated': False, 'production_promotion': False}
    write(output / 'report.json', report)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data', type=Path, default=Path('data/local/popsign-vocabulary-15-2026-11-25'))
    p.add_argument('--output', type=Path, default=Path('data/local/models/popsign-vocabulary-experiments-2026-11-26'))
    p.add_argument('--epochs', type=int, default=30)
    args = p.parse_args()
    if not 1 <= args.epochs <= 30:
        p.error('This fixed experiment is bounded to 1–30 epochs')
    torch.set_num_threads(2)
    root, out = args.data.resolve(), args.output.resolve()
    if out.is_relative_to(root):
        p.error('Keep experiment artifacts outside the source dataset')
    out.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(out).free < 8 * 1024**3 + 256 * 1024**2:
        p.error('Preserve 8 GiB plus the bounded training caches')
    if (out / 'comparison.json').exists():
        p.error('Completed experiment exists; preserve its results')
    records = checked_vocabulary_records(root)
    labels = json.loads((root / 'manifest.json').read_text())['labels']
    write(out / 'data-audit.json', audit(root, records))
    write(out / 'environment.json', {'python': sys.version, 'platform': platform.platform(),
                                    'packages': {d.metadata['Name']: d.version for d in importlib.metadata.distributions()},
                                    'command': list(sys.argv),
                                    'source_sha256': {str(f): file_hash(f) for f in [Path(__file__),
                                      Path('src/neosignis/training/vocabulary_experiment.py'),
                                      Path('src/neosignis/training/popsign_model.py'),
                                      Path('src/neosignis/training/classification_metrics.py')]}})
    if not (out / 'smoke/smoke.json').exists():
        smoke(root, records, labels, out / 'smoke')
    baseline = out / 'baseline-rgb64'
    command = [sys.executable, 'scripts/data/train_popsign_pilot.py', '--vocabulary', '--data', str(root),
               '--output', str(baseline), '--epochs', str(args.epochs), '--max-clips', '180', '--deterministic']
    if not (baseline / 'report.json').exists():
        with (out / 'baseline-rgb64.log').open('w') as log:
            subprocess.run(command, check=True, stdout=log, stderr=subprocess.STDOUT)
    reports = {'baseline-rgb64': json.loads((baseline / 'report.json').read_text())}
    print(json.dumps({'experiment': 'baseline-rgb64', 'validation': reports['baseline-rgb64']['after']['validation']}), flush=True)
    images128 = prepare_cache(root, out / 'cache128', records, 128)
    for name, representation in [('rgb128', 'rgb'), ('motion128', 'temporal_difference')]:
        if (out / name / 'report.json').exists():
            reports[name] = json.loads((out / name / 'report.json').read_text())
        else:
            reports[name] = train_variant(images128, records, labels, root, out / name, representation, args.epochs)
    targets = [labels.index(r['label']) for r in records]
    fitting = [i for i, r in enumerate(records) if r['publisher_split'] == 'train']
    validation = [i for i, r in enumerate(records) if r['publisher_split'] == 'val']
    majority = max(range(len(labels)), key=lambda i: sum(targets[j] == i for j in fitting))
    majority_score = classification_metrics([targets[i] for i in validation], [majority] * len(validation), labels)
    comparisons = []
    for name, report in reports.items():
        path = out / name
        if (report['model']['dataset_manifest_sha256'] != file_hash(root / 'manifest.json')
                or report['model']['epochs'] != args.epochs or report['model']['seed'] != SEED
                or report['model']['labels'] != labels
                or report['training_ids'] != [records[i]['id'] for i in fitting]
                or report['validation_ids'] != [records[i]['id'] for i in validation]):
            raise ValueError('Existing report belongs to a different experiment')
        if name == 'baseline-rgb64':
            model, config = load_vocabulary_checkpoint(path)
            with np.load(path / 'rgb-cache.npz', allow_pickle=False) as cache:
                images = cache['frames']
            representation, side = 'rgb', 64
        else:
            model, config = load_checkpoint(path)
            images, representation, side = images128, config['representation'], 128
        profile = latency(model, images, fitting[0], representation)
        decode_times = []
        for _ in range(3):
            start = time.perf_counter()
            decoded, detail = decode_rgb((root / records[fitting[0]]['path']).read_bytes(), allow_audio=True, side=side)
            feature_batch(decoded[None], [0], representation)
            decode_times.append((time.perf_counter() - start) * 1000)
        profile['decode_and_feature_ms'] = {'median': float(np.median(decode_times)), 'p95': float(np.percentile(decode_times, 95)),
                                           'repetitions': 3, 'includes': 'local_file_read_full_decode_sampling_resize_and_representation',
                                           'excludes': 'capture_wait_network_signing_segmentation'}
        profile['sample_id'] = records[fitting[0]]['id']
        profile['source_clip_duration_ms'] = detail['duration_ms']
        write(path / 'latency.json', profile)
        per_id = {}
        actual, predicted = report['after']['validation']['actual'], report['after']['validation']['predictions']
        for n, i in enumerate(validation):
            stats = per_id.setdefault(records[i]['signer_id'], {'examples': 0, 'correct': 0})
            stats['examples'] += 1
            stats['correct'] += int(actual[n] == predicted[n])
        for stats in per_id.values():stats['accuracy'] = stats['correct'] / stats['examples']
        write(path / 'validation-by-publisher-id.json', per_id)
        comparisons.append({'experiment': name, 'side': side, 'representation': representation,
                            'train_accuracy': report['after']['train']['accuracy'],
                            'validation_accuracy': report['after']['validation']['accuracy'],
                            'validation_macro_f1': report['after']['validation']['macro_f1'],
                            'validation_correct': report['after']['validation']['correct'],
                            'latency': profile, 'peak_process_rss_bytes': report['peak_process_rss_bytes'],
                            'elapsed_s': report['elapsed_s'], 'checkpoint_sha256': config['checkpoint_sha256'],
                            'checkpoint_roundtrip_passed': report['checkpoint_roundtrip_passed']})
    selected = max(comparisons, key=lambda r: (r['validation_macro_f1'], r['validation_accuracy'], -r['latency']['median_ms']))
    result = {'status': 'three_fixed_experiments_completed_not_promoted', 'dataset_manifest_sha256': file_hash(root / 'manifest.json'),
              'labels': labels, 'majority_baseline': majority_score, 'experiments': comparisons,
              'selected_by_development_macro_f1_then_accuracy_then_latency': selected['experiment'],
              'selection_used_validation': True, 'independent_final_test_available': False,
              'test_examples_used': 0, 'linguistic_review_completed': False, 'camera_validated': False,
              'confidence_calibrated': False, 'unsupported_sign_rejection_evaluated': False,
              'production_promotion': False, 'experimental_demo_status': 'offline_recognition_candidate_only_live_demo_requires_language_and_camera_validation'}
    write(out / 'comparison.json', result)
    write(out / 'selection.json', {'selected_experiment': selected['experiment'],
        'checkpoint': str(out / selected['experiment'] / 'model.pt'),
        'model_config': str(out / selected['experiment'] / 'model.json'),
        'checkpoint_sha256': selected['checkpoint_sha256'], 'dataset_manifest_sha256': result['dataset_manifest_sha256'],
        'selection_metric': 'development_macro_f1_then_accuracy_then_inference_latency',
        'validation_used_for_selection': True, 'independent_test_used': False,
        'production_promotion': False, 'linguistic_review_completed': False})
    print(json.dumps(result, indent=2), flush=True)


if __name__ == '__main__':
    main()
