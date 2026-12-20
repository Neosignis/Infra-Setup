"""Reserve checked publisher-validation recordings without fitting or inference."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import stat
from zipfile import ZipFile

from neosignis.training.alignment import inspect_video
from neosignis.training.evaluation import (assert_fitting_excludes_evaluation, candidate_rejection,
    file_sha256, guard_records, ordered_candidates, read_json, text_sha256, verify_snapshot)
from neosignis.training.how2sign import How2SignArchive
from neosignis.training.prepared import load_publisher_labels, source_group

ROOT = Path(__file__).resolve().parents[2]
BASE = Path('data/local/prepared/how2sign-pilot-v1')
LOCAL = Path('data/local/how2sign/research-only/val')
DEFAULT_LOCK = Path('ml/evaluation/how2sign-holdout-v1.lock.json')


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + '\n')


def write_jsonl(path, values):
    Path(path).write_text(''.join(json.dumps(value, sort_keys=True, allow_nan=False) + '\n' for value in values))


def collect_exposures(catalogue, prepared_root):
    """Known local exposure only; no claim that upstream selection was blind."""
    by_id, origins, sources = {r['id']: r for r in catalogue}, {}, []
    paths = [LOCAL / 'front/decode-probe.json', LOCAL / 'front/preview/source.json',
             Path('data/local/models/unisign/baseline.json'), prepared_root / 'val/manifest.json']
    paths += sorted(Path('data/local/runs').glob('*/config.json'))
    for path in paths:
        data = read_json(path)
        ids = set(data.get('validation_ids', []))
        if path.name == 'decode-probe.json': ids.update(r['id'] for r in data['results'])
        if path.name == 'source.json': ids.add(data['source_reference']['SENTENCE_NAME'])
        if path.name == 'baseline.json': ids.add(data['clip_id'])
        if path == prepared_root / 'val/manifest.json': ids.update(r['id'] for r in data['records'])
        for id_ in ids:
            if id_ not in by_id: raise ValueError('Exposure ID missing from source catalogue')
            origins.setdefault(id_, []).append(str(path))
        sources.append({'path': str(path), 'sha256': file_sha256(path), 'exposed_validation_ids': len(ids)})
    records = [guard_records([by_id[id_]])[0] | {'exposure_sources': sorted(paths)}
               for id_, paths in sorted(origins.items())]
    return records, sources


def freeze(args):
    output, lock_path = args.output.resolve(), args.lock.resolve()
    if output.exists() or lock_path.exists():
        raise ValueError('Freeze already exists; use --verify or create a separately versioned policy/output/lock')
    if not output.is_relative_to((ROOT / 'data/local/evaluation').resolve()):
        raise ValueError('Keep frozen media under ignored data/local/evaluation')
    if not lock_path.is_relative_to((ROOT / 'ml/evaluation').resolve()):
        raise ValueError('Keep the tracked reservation under ml/evaluation')
    policy = read_json(args.policy)
    if (policy.get('schema_version') != 'neosignis.evaluation-freeze-policy.v1'
            or policy['publisher_split'] != 'val' or policy['training_eligible'] is not False
            or not 1 <= policy['requested_recordings'] <= 64):
        raise ValueError('Invalid bounded publisher-validation reservation policy')
    train_path = args.prepared_root / 'train/manifest.json'
    train = read_json(train_path)
    labels_sha = file_sha256(args.training_labels)
    if labels_sha != train['source_identity']['labels_sha256']:
        raise ValueError('Publisher training annotation source changed')
    labels = load_publisher_labels(args.training_labels)
    publisher_training = [{'id': key[:-4], 'source_video_group': source_group(key), 'signer_id': None}
                          for key in labels]
    training_review = read_json(args.training_review / 'review-manifest.json')
    if (training_review['train_manifest_sha256'] != file_sha256(train_path)
            or {r['id'] for r in training_review['records']} != {r['id'] for r in train['records']}):
        raise ValueError('Training video identities do not match prepared fitting corpus')
    fitting = [dict(r, video_sha256=r['source_video_sha256'], signer_id=None,
                    source_video_group=source_group(r['id'])) for r in training_review['records']]
    catalogue_path = args.prepared_root / 'val/catalogue.jsonl'
    catalogue = [json.loads(line) for line in catalogue_path.read_text().splitlines() if line.strip()]
    exposed, exposure_sources = collect_exposures(catalogue, args.prepared_root)
    source = How2SignArchive(args.archive, args.inventory, args.references, split='val', usage='evaluation')
    if source.references_sha256 != train['source_identity']['validation_references_sha256']:
        raise ValueError('Validation annotation source changed')
    with args.references.open(newline='', encoding='utf-8-sig') as stream:
        annotations = {r['SENTENCE_NAME']: r for r in csv.DictReader(stream, delimiter='\t')}
    by_id = {record['id']: record for record in catalogue}
    if len(by_id) != len(catalogue) or set(by_id) != {c.id for c in source.records}:
        raise ValueError('Source catalogue differs from checked archive/reference join')
    candidates = []
    for clip in source.records:
        r = by_id[clip.id]
        if (r['video_sha256'] != clip.sha256 or r['text'] != clip.text
                or r['member'] != clip.member or r['source_video_group'] != source_group(clip.id)
                or annotations[clip.id]['VIDEO_ID'] != r['source_video_group']):
            raise ValueError('Source ID, group, English reference or media identity changed')
        candidates.append(dict(r, bytes=clip.bytes,
                               reference_duration_ms=(clip.reference_end_s - clip.reference_start_s) * 1000))
    ordered, decisions = ordered_candidates(candidates, publisher_training + fitting, exposed, policy)
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_name('.' + output.name + '.building')
    staging.mkdir(mode=0o700, exist_ok=False)
    (staging / 'videos').mkdir(mode=0o700)
    selected, references = [], []
    with ZipFile(args.archive) as archive:
        for candidate in ordered:
            id_ = candidate['id']
            if len(selected) == policy['requested_recordings']:
                decisions[id_].update(status='excluded', reasons=['not_selected_by_fixed_sample_capacity'])
                continue
            # Reserve the complete source-video group, including its sibling clips.
            if any(r['source_video_group'] == candidate['source_video_group'] for r in selected):
                decisions[id_].update(status='excluded', reasons=['reserved_evaluation_source_video'])
                continue
            member = archive.getinfo(candidate['member'])
            if (member.flag_bits & 1 or stat.S_ISLNK(member.external_attr >> 16)
                    or member.file_size != candidate['bytes']):
                raise ValueError('Archive member changed or became unsafe')
            payload = archive.read(member)  # Full selected-member CRC checked by ZipFile.
            if len(payload) != candidate['bytes']:
                raise ValueError('Selected media size changed')
            path = staging / 'videos' / (id_ + '.mp4')
            path.write_bytes(payload)
            if file_sha256(path) != candidate['video_sha256']:
                raise ValueError('Selected media hash changed')
            try:
                technical = inspect_video(path)
                reasons = candidate_rejection(candidate, selected, technical, policy)
            except ValueError as exc:
                reasons = ['source_video_decode_check_failed']
                decisions[id_]['decode_error'] = str(exc)
            if reasons:
                decisions[id_].update(status='excluded', reasons=reasons)
                path.unlink()  # Only the just-created staging copy, never source footage.
                continue
            record = {key: candidate[key] for key in ('id', 'publisher_split', 'source_video_group',
                                                      'signer_id', 'video_sha256', 'bytes', 'reference_duration_ms')}
            record.update(video_path=str(path.relative_to(staging)), original_archive_member=candidate['member'],
                          archive_member_crc32=member.CRC, reference_text_sha256=text_sha256(candidate['text']),
                          technical=technical, linguistic_review='pending', alignment_review='pending',
                          training_eligible=False)
            selected.append(record)
            references.append({'id': id_, 'text': candidate['text'], 'reference_status': 'unreviewed_publisher_annotation'})
            decisions[id_].update(status='reserved_evaluation', reasons=[])
            print(json.dumps({'recordings_frozen': len(selected), 'requested': policy['requested_recordings'],
                              'video_bytes': sum(r['bytes'] for r in selected)}), flush=True)
    if len(selected) != policy['requested_recordings']:
        raise ValueError('Insufficient eligible recordings; incomplete staging retained, no lock published')
    for id_ in source.missing_video_ids:
        decisions[id_] = {'id': id_, 'source_video_group': annotations[id_]['VIDEO_ID'], 'signer_id': None,
                          'status': 'excluded', 'reasons': ['missing_source_video']}
    for id_ in source.unreferenced_video_ids:
        decisions[id_] = {'id': id_, 'source_video_group': source_group(id_), 'signer_id': None,
                          'status': 'excluded', 'reasons': ['missing_english_reference']}
    write_json(staging / 'selection-policy.json', policy)
    write_jsonl(staging / 'references.private.jsonl', references)
    write_jsonl(staging / 'exclusions.private.jsonl', [decisions[k] for k in sorted(decisions)])
    write_json(staging / 'prior-exposure.json', {'records': exposed, 'evidence_files': exposure_sources,
               'scope': 'known_local_inspection_and_development_logs_only',
               'transient_browser_inputs_and_upstream_model_selection_not_fully_auditable': True})
    artifacts = {key: {'path': name, 'sha256': file_sha256(staging / name)} for key, name in {
        'policy': 'selection-policy.json', 'references': 'references.private.jsonl',
        'decisions': 'exclusions.private.jsonl', 'prior_exposure': 'prior-exposure.json'}.items()}
    manifest = {'schema_version': 'neosignis.frozen-video-evaluation.v1', 'evaluation_id': policy['evaluation_id'],
                'created_at': datetime.now(timezone.utc).isoformat(), 'purpose': policy['purpose'],
                'publisher_split': 'val', 'training_eligible': False, 'records': selected, 'artifacts': artifacts,
                'source_archive_sha256': source.archive_sha256, 'reference_source_sha256': source.references_sha256,
                'source_inventory_sha256': file_sha256(args.inventory), 'catalogue_sha256': file_sha256(catalogue_path),
                'training_manifest_sha256': file_sha256(train_path), 'publisher_training_labels_sha256': labels_sha,
                'known_local_exposure_ids': len(exposed), 'known_local_exposure_groups': len({r['source_video_group'] for r in exposed}),
                'prepared_training_examples_checked': len(fitting), 'publisher_training_annotations_checked': len(labels),
                'known_training_or_prior_inspection_overlap': False,
                'signer_identities_unknown': len(selected), 'signer_disjointness_verified': False,
                'pretrained_model_prior_how2sign_exposure': True, 'independent_final_test': False,
                'linguistic_review_completed': False, 'full_temporal_alignment_approved': False,
                'pose_features_prepared': False, 'model_evaluation_run': False,
                'human_corrections_require_new_version': True}
    write_json(staging / 'manifest.json', manifest)
    (staging / 'README.txt').write_text(
        'FROZEN TECHNICAL EVALUATION INPUTS\nKeep these recordings outside fitting and hyperparameter tuning.\n'
        'The existing two development clips remain separate. All English references are pending ASL review.\n'
        'Unknown signer identities remain null; source-video separation is not signer separation.\n'
        'The base model already used How2Sign; this is not an independent final test.\n'
        'Do not edit labels or replace files in place. Reviewed corrections require a new version.\n'
        'No training, inference scoring, cloud resource or network download was started by this freeze.\n')
    output_relative = output.relative_to(ROOT)
    lock = {'schema_version': 'neosignis.evaluation-reservation-lock.v1', 'evaluation_id': policy['evaluation_id'],
            'manifest_path': str(output_relative / 'manifest.json'), 'manifest_sha256': file_sha256(staging / 'manifest.json'),
            'reserved_records': guard_records(selected), 'training_eligible': False,
            'signer_disjointness_verified': False, 'independent_final_test': False}
    staging.rename(output)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('x') as stream: stream.write(json.dumps(lock, indent=2, sort_keys=True) + '\n')
    verified = verify_snapshot(lock_path, ROOT)
    guard = assert_fitting_excludes_evaluation(fitting, lock_path, ROOT)
    counts = Counter(reason for decision in decisions.values() for reason in decision['reasons'])
    return verified | {'new_freeze_created': True, 'source_groups': len({r['source_video_group'] for r in selected}),
        'source_video_bytes': sum(r['bytes'] for r in selected), 'video_frames': sum(r['technical']['frames'] for r in selected),
        'known_prior_exposure_ids': len(exposed), 'known_prior_exposure_groups': len({r['source_video_group'] for r in exposed}),
        'candidate_recordings': len(candidates), 'decision_rows': len(decisions), 'exclusions_by_reason': dict(counts),
        'prepared_training_examples_checked': len(fitting), 'publisher_training_annotations_checked': len(labels),
        'fitting_guard': guard, 'manifest_path': str(output_relative / 'manifest.json'),
        'lock_path': str(lock_path.relative_to(ROOT)), 'independent_final_test': False,
        'linguistic_review_completed': False, 'pose_features_prepared': False, 'model_evaluation_run': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, default=Path('/Users/user/Downloads/val_rgb_front_clips.zip'))
    parser.add_argument('--inventory', type=Path, default=LOCAL / 'front/val_rgb_front_clips.integrity.json')
    parser.add_argument('--references', type=Path, default=LOCAL / 'annotations/how2sign_val.csv')
    parser.add_argument('--prepared-root', type=Path, default=BASE)
    parser.add_argument('--training-labels', type=Path, default=Path('data/local/how2sign/preparation/labels.train.source'))
    parser.add_argument('--training-review', type=Path, default=Path('data/local/reviews/how2sign-training-32-2026-11-20'))
    parser.add_argument('--policy', type=Path, default=Path('ml/evaluation/how2sign-holdout-v1.policy.json'))
    parser.add_argument('--output', type=Path, default=Path('data/local/evaluation/how2sign-holdout-v1'))
    parser.add_argument('--lock', type=Path, default=DEFAULT_LOCK)
    parser.add_argument('--verify', action='store_true', help='Recheck the frozen files; do not select, train or score')
    args = parser.parse_args()
    result = verify_snapshot(args.lock, ROOT) if args.verify else freeze(args)
    print(json.dumps(result, indent=2), flush=True)


if __name__ == '__main__': main()
