"""Train an experimental A–Z recognizer from private, reviewed video folders."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import random
from string import ascii_uppercase
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = ROOT / 'data/local'
MIME = {'.mp4': 'video/mp4', '.mov': 'video/mp4', '.webm': 'video/webm'}
LETTERS = list(ascii_uppercase)
MAX_CLIP_BYTES = 16 * 1024**2
SEED = 20261215


def discover(root):
    groups = defaultdict(list)
    for folder in sorted(root.iterdir()):
        letter = folder.name.upper()
        if (folder.is_dir() and not folder.is_symlink()
                and len(letter) == 1 and letter in ascii_uppercase):
            groups[letter].extend(path for path in sorted(folder.iterdir())
                                  if path.suffix.lower() in MIME and path.is_file() and not path.is_symlink())
    missing = [letter for letter in LETTERS if not groups[letter]]
    if missing:
        raise ValueError(f'Need videos in each letter folder. Check {", ".join(missing)}.')
    return [(letter, path) for letter in LETTERS for path in groups[letter]]


def split_records(records, holdout_signer=None):
    if holdout_signer is not None:
        train = [i for i, row in enumerate(records) if row['signer'] != holdout_signer]
        evaluation = [i for i, row in enumerate(records) if row['signer'] == holdout_signer]
        if not evaluation:
            raise ValueError('The requested holdout signer has no tagged clips')
        if {records[i]['label'] for i in train} != set(LETTERS):
            raise ValueError('The requested signer holdout would remove letters from training')
        return train, evaluation, 'signer_holdout'
    groups = defaultdict(list)
    for index, record in enumerate(records):
        groups[record['label']].append(index)
    rng = random.Random(SEED)
    evaluation = sorted(rng.choice(indices) for indices in groups.values() if len(indices) >= 2)
    if not evaluation:
        raise ValueError('Need at least one letter with two distinct videos to evaluate held-out takes')
    reserved = set(evaluation)
    return [i for i in range(len(records)) if i not in reserved], evaluation, 'take_holdout'


def train(args):
    import numpy as np
    import torch

    from neosignis.training.classification_metrics import classification_metrics
    from neosignis.training.popsign_model import decode_rgb, make_model, tensorize

    source, output = args.videos.resolve(), args.output.resolve()
    if not output.is_relative_to(PRIVATE.resolve()) or output.is_relative_to(source):
        raise ValueError('Use a new output directory under data/local, outside the video folder')
    if output.exists():
        raise ValueError('Choose a new run directory to preserve previous results')

    signers = json.loads(args.signers.read_text(encoding='utf-8')) if args.signers else {}
    clips = discover(source)
    relative_paths = {path.relative_to(source).as_posix() for _, path in clips}
    if args.signers and (not isinstance(signers, dict) or set(signers) != relative_paths
                         or any(not isinstance(value, str) or not value.strip()
                                for value in signers.values())):
        raise ValueError('Signer map must give a signer code for every relative video path')
    if args.holdout_signer is not None and not args.signers:
        raise ValueError('A signer holdout needs a complete signer map')
    records, images, duplicates = [], [], []
    fingerprints = {}
    for label, path in clips:
        relative = path.relative_to(source).as_posix()
        with path.open('rb') as stream:
            payload = stream.read(MAX_CLIP_BYTES + 1)
        digest = sha256(payload).hexdigest()
        if digest in fingerprints:
            original = fingerprints[digest]
            if original['label'] != label:
                raise ValueError(f'Identical video bytes assigned to different letters: {relative} and {original["file"]}')
            if signers.get(relative) != original['signer']:
                raise ValueError(f'Identical video bytes assigned to different signers: {relative} and {original["file"]}')
            duplicates.append({'file': relative, 'same_as': original['file'], 'sha256': digest})
            continue
        try:
            frames, metadata = decode_rgb(payload, MIME[path.suffix.lower()], allow_audio=True)
        except (OSError, ValueError) as exc:
            raise ValueError(f'Could not decode {relative}: {exc}') from exc
        record = {'label': label, 'file': relative, 'sha256': digest,
                  'signer': signers.get(relative), 'video': metadata}
        records.append(record)
        fingerprints[digest] = record
        images.append(frames)

    counts = defaultdict(int)
    for record in records:
        counts[record['label']] += 1
    singletons = [letter for letter in LETTERS if counts[letter] == 1]
    if singletons and not args.allow_training_only_letters and args.holdout_signer is None:
        raise ValueError(f'Only one distinct video for {", ".join(singletons)}. '
                         'Use --allow-training-only-letters to leave them out of the take evaluation.')
    fit, evaluation, split = split_records(records, args.holdout_signer)
    torch.manual_seed(SEED)
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    model = make_model(label_count=len(LETTERS))
    optimizer = torch.optim.AdamW(model.parameters(), lr=.001, weight_decay=.001)
    inputs = tensorize(np.stack(images))
    targets = torch.tensor([LETTERS.index(row['label']) for row in records])

    def score(model, indices):
        model.eval()
        with torch.inference_mode():
            predictions = [model(inputs[batch]).argmax(dim=1).tolist()
                           for batch in torch.tensor(indices).split(8)]
        return classification_metrics(targets[indices].tolist(),
                                      [p for batch in predictions for p in batch], LETTERS)

    history = []
    for epoch in range(1, args.epochs + 1):
        model.train()
        loss_sum = 0.
        for batch in torch.tensor(fit)[torch.randperm(len(fit))].split(8):
            optimizer.zero_grad(set_to_none=True)
            loss = torch.nn.functional.cross_entropy(model(inputs[batch]), targets[batch])
            if not torch.isfinite(loss):
                raise ValueError('Nonfinite alphabet training loss')
            loss.backward()
            optimizer.step()
            loss_sum += loss.item() * len(batch)
        history.append({'epoch': epoch, 'training_loss': loss_sum / len(fit)})

    fitting_metrics = score(model, fit)
    evaluation_metrics = score(model, evaluation)
    train_signers = {records[i]['signer'] for i in fit}
    evaluation_signers = {records[i]['signer'] for i in evaluation}
    evaluation_letters = sorted({records[i]['label'] for i in evaluation})
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / 'run'
        staged.mkdir(mode=0o700)
        weights = staged / 'model.pt'
        torch.save(model.state_dict(), weights)
        restored = make_model(label_count=len(LETTERS))
        restored.load_state_dict(torch.load(weights, map_location='cpu', weights_only=True))
        if score(restored, evaluation)['predictions'] != evaluation_metrics['predictions']:
            raise ValueError('The saved model did not reproduce the evaluation predictions')
        report = {'status': 'experimental', 'model_family': 'proprietary_asl_alphabet_v1',
                  'representation': 'whole_clip_rgb', 'letters': LETTERS,
                  'seed': SEED, 'epochs': args.epochs, 'split': split,
                  'signer_metadata_provided': bool(signers), 'evaluation_letters': evaluation_letters,
                  'signer_overlap_count': len(train_signers & evaluation_signers) if signers else None,
                  'fit_indices': fit, 'evaluation_indices': evaluation, 'records': records,
                  'duplicate_files_skipped': duplicates,
                  'letters_without_evaluation': sorted(set(LETTERS) - set(evaluation_letters)),
                  'fitting_metrics': fitting_metrics, 'evaluation_metrics': evaluation_metrics,
                  'history': history, 'checkpoint_sha256': sha256(weights.read_bytes()).hexdigest(),
                  'checkpoint_roundtrip_passed': True, 'production_promotion': False}
        (staged / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        if output.exists():
            raise FileExistsError(output)
        staged.rename(output)
    return {'report': str(output / 'report.json'), 'split': split,
            'train_clips': len(fit), 'evaluation_clips': len(evaluation),
            'evaluation_letters': len(evaluation_letters),
            'letters_without_evaluation': sorted(set(LETTERS) - set(evaluation_letters)),
            'duplicates_skipped': len(duplicates),
            'correct': evaluation_metrics['correct'], 'accuracy': evaluation_metrics['accuracy']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--videos', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--signers', type=Path, help='JSON mapping relative video paths to signer codes')
    parser.add_argument('--holdout-signer', help='Exclude this signer from fitting across all letters')
    parser.add_argument('--allow-training-only-letters', action='store_true',
                        help='When a letter has one distinct clip, keep it in fitting and omit it from take evaluation')
    parser.add_argument('--epochs', type=int, default=20)
    args = parser.parse_args()
    if not 1 <= args.epochs <= 50:
        parser.error('Choose 1–50 epochs')
    try:
        print(json.dumps(train(args), indent=2))
    except (OSError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
