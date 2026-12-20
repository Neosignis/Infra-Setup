"""Evaluation reservations, immutable receipts and fitting leakage checks.

This module has no model dependency. A source-video group is not a signer ID.
Gold text lives separately and is never opened by the fitting guard.
"""
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def text_sha256(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def read_json(path):
    path = Path(path)
    if path.is_symlink() or not 0 < path.stat().st_size <= 8 * 1024**2:
        raise ValueError('Invalid or oversized freeze metadata')
    return json.loads(path.read_text())


def safe_file(root, name):
    root = Path(root).resolve()
    relative = PurePosixPath(name)
    if relative.is_absolute() or '..' in relative.parts or '\\' in name:
        raise ValueError('Unsafe evaluation artifact path')
    path = root / name
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError('Evaluation artifact escaped its root')
    return path


def identities(record):
    id_, group = record.get('id'), record.get('source_video_group')
    signer = record.get('signer_id')
    if not isinstance(id_, str) or not id_ or not isinstance(group, str) or not group:
        raise ValueError('Record and source-video identities are required')
    if signer is not None and (not isinstance(signer, str) or not signer):
        raise ValueError('Signer identity must be explicit or null')
    hashes = {record[key] for key in ('video_sha256', 'source_video_sha256') if record.get(key)}
    for digest in hashes:
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('Invalid source-video hash')
    return id_, group, signer, hashes


def protection_index(records):
    ids, groups, signers, hashes = set(), set(), set(), set()
    for record in records:
        id_, group, signer, content = identities(record)
        ids.add(id_); groups.add(group); hashes.update(content)
        if signer is not None: signers.add(signer)
    return {'ids': ids, 'groups': groups, 'signers': signers, 'hashes': hashes}


def overlap_reasons(record, protected, *, prefix):
    id_, group, signer, hashes = identities(record)
    return [prefix + suffix for suffix, found in (
        ('_id', id_ in protected['ids']),
        ('_source_video', group in protected['groups']),
        ('_video_hash', bool(hashes & protected['hashes'])),
        ('_known_signer', signer is not None and signer in protected['signers']),
    ) if found]


def ordered_candidates(records, fitting_records, exposed_records, policy):
    """Keep publisher partitions; order eligible val inputs without model scores."""
    ids = [r['id'] for r in records]
    if len(ids) != len(set(ids)) or not ids:
        raise ValueError('Candidate IDs must be nonempty and unique')
    fitting, exposed = protection_index(fitting_records), protection_index(exposed_records)
    eligible, decisions = [], {}
    for record in records:
        id_, group, signer, hashes = identities(record)
        if len(hashes) != 1:
            raise ValueError('A candidate requires exactly one source-video hash')
        reasons = overlap_reasons(record, fitting, prefix='known_training')
        reasons += overlap_reasons(record, exposed, prefix='previous_inspection')
        if record.get('publisher_split') != policy['publisher_split']:
            reasons.append('publisher_split_not_reserved_evaluation')
        duration = record.get('reference_duration_ms')
        if (type(duration) not in (int, float) or not math.isfinite(duration)
                or not policy['reference_duration_ms_min'] <= duration <= policy['reference_duration_ms_max']):
            reasons.append('outside_declared_reference_duration')
        size = record.get('bytes')
        if type(size) is not int or not 0 < size <= policy['max_video_bytes']:
            reasons.append('outside_declared_video_byte_bound')
        decisions[id_] = {'id': id_, 'source_video_group': group, 'signer_id': signer,
                          'status': 'excluded' if reasons else 'eligible', 'reasons': reasons}
        if not reasons: eligible.append(record)
    seed = policy['selection_seed']
    eligible.sort(key=lambda r: text_sha256(seed + ':' + r['id']))
    return eligible, decisions


def candidate_rejection(record, selected, technical, policy):
    reasons = overlap_reasons(record, protection_index(selected), prefix='reserved_evaluation')
    if sum(r['bytes'] for r in selected) + record['bytes'] > policy['max_total_video_bytes']:
        reasons.append('total_video_byte_budget')
    span = technical['last_pts_ms']
    if not policy['decoded_timestamp_span_ms_min'] <= span <= policy['decoded_timestamp_span_ms_max']:
        reasons.append('outside_declared_decoded_span')
    tolerance = max(policy['duration_disagreement_tolerance_ms'],
                    policy['duration_disagreement_tolerance_fraction'] * record['reference_duration_ms'])
    if abs(span - record['reference_duration_ms']) > tolerance:
        reasons.append('reference_video_duration_disagreement')
    return reasons


def guard_records(records):
    return [{'id': r['id'], 'source_video_group': r['source_video_group'],
             'signer_id': r['signer_id'], 'video_sha256': r['video_sha256']} for r in records]


def validate_lock(lock_path, project_root):
    """Read identities only, never evaluation reference text or model features."""
    lock_path, project_root = Path(lock_path), Path(project_root)
    lock = read_json(lock_path)
    if lock.get('schema_version') != 'neosignis.evaluation-reservation-lock.v1':
        raise ValueError('Unrecognized evaluation lock')
    manifest_path = safe_file(project_root, lock['manifest_path'])
    if file_sha256(manifest_path) != lock['manifest_sha256']:
        raise ValueError('Frozen evaluation manifest changed')
    manifest = read_json(manifest_path)
    if (manifest.get('schema_version') != 'neosignis.frozen-video-evaluation.v1'
            or manifest.get('training_eligible') is not False
            or manifest['evaluation_id'] != lock['evaluation_id']
            or guard_records(manifest['records']) != lock['reserved_records']):
        raise ValueError('Evaluation identity reservation differs from frozen manifest')
    if len({r['id'] for r in manifest['records']}) != len(manifest['records']) or not manifest['records']:
        raise ValueError('Invalid frozen evaluation identities')
    protection_index(manifest['records'])
    return lock, manifest, manifest_path.parent


def assert_fitting_excludes_evaluation(records, lock_path, project_root):
    lock, manifest, _ = validate_lock(lock_path, project_root)
    protected = protection_index(lock['reserved_records'])
    conflicts = [{'id': record['id'], 'reasons': reasons} for record in records
                 if (reasons := overlap_reasons(record, protected, prefix='frozen_evaluation'))]
    if conflicts:
        raise ValueError('Fitting data intersects frozen evaluation reservation: ' + json.dumps(conflicts))
    return {'evaluation_id': lock['evaluation_id'], 'lock_sha256': file_sha256(lock_path),
            'manifest_sha256': lock['manifest_sha256'], 'fitting_records_checked': len(records),
            'known_record_or_source_overlap': False, 'signer_disjointness_verified': False,
            'signer_overlap_status': 'unresolved_when_signer_identities_are_missing',
            'evaluation_references_opened': False}


def verify_snapshot(lock_path, project_root):
    lock, manifest, root = validate_lock(lock_path, project_root)
    for item in manifest['artifacts'].values():
        path = safe_file(root, item['path'])
        if file_sha256(path) != item['sha256']:
            raise ValueError('Frozen evaluation artifact changed: ' + item['path'])
    reference_file = safe_file(root, manifest['artifacts']['references']['path'])
    references = [json.loads(line) for line in reference_file.read_text().splitlines() if line.strip()]
    if [r['id'] for r in references] != [r['id'] for r in manifest['records']]:
        raise ValueError('Frozen reference IDs/order changed')
    for record, reference in zip(manifest['records'], references):
        path = safe_file(root, record['video_path'])
        if path.stat().st_size != record['bytes'] or file_sha256(path) != record['video_sha256']:
            raise ValueError('Frozen evaluation video changed: ' + record['id'])
        if text_sha256(reference['text']) != record['reference_text_sha256']:
            raise ValueError('Frozen evaluation reference changed: ' + record['id'])
    return {'status': 'frozen_evaluation_integrity_passed', 'evaluation_id': lock['evaluation_id'],
            'recordings': len(manifest['records']), 'manifest_sha256': lock['manifest_sha256'],
            'linguistic_review_completed': False, 'signer_disjointness_verified': False,
            'training_eligible': False, 'inference_performed_by_check': False}


@dataclass(frozen=True)
class EvaluationVideo:
    id: str
    source_video_group: str
    signer_id: str | None
    reference: str
    path: Path
    sha256: str
    bytes: int

    def read_video(self):
        if self.path.is_symlink() or self.path.stat().st_size != self.bytes:
            raise ValueError('Frozen evaluation video changed')
        with self.path.open('rb') as stream:
            payload = stream.read(self.bytes + 1)
        if len(payload) != self.bytes or hashlib.sha256(payload).hexdigest() != self.sha256:
            raise ValueError('Frozen evaluation video changed')
        return payload


class FrozenEvaluationSet:
    """Evaluation-only video access; targets never enter the fitting guard."""
    def __init__(self, lock_path, project_root, *, usage='evaluation'):
        if usage != 'evaluation':
            raise ValueError('Frozen recordings are evaluation only, never fitting or tuning inputs')
        verify_snapshot(lock_path, project_root)
        _, manifest, root = validate_lock(lock_path, project_root)
        refs = [json.loads(line) for line in safe_file(root, manifest['artifacts']['references']['path'])
                .read_text().splitlines() if line.strip()]
        self.records = tuple(EvaluationVideo(r['id'], r['source_video_group'], r['signer_id'], ref['text'],
                              safe_file(root, r['video_path']), r['video_sha256'], r['bytes'])
                             for r, ref in zip(manifest['records'], refs))

    def __len__(self):
        return len(self.records)

    def __getitem__(self, index):
        return self.records[index]
