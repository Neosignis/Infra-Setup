"""Frozen identities and leakage barriers; synthetic fixtures are not ASL scores."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from neosignis.training.evaluation import (assert_fitting_excludes_evaluation, candidate_rejection,
    file_sha256, FrozenEvaluationSet, guard_records, ordered_candidates, text_sha256, verify_snapshot)

POLICY = {'publisher_split': 'val', 'selection_seed': 'fixed-seed',
          'reference_duration_ms_min': 2000, 'reference_duration_ms_max': 20000,
          'max_video_bytes': 1000, 'max_total_video_bytes': 1500,
          'decoded_timestamp_span_ms_min': 1000, 'decoded_timestamp_span_ms_max': 29500,
          'duration_disagreement_tolerance_ms': 1000, 'duration_disagreement_tolerance_fraction': .2}


def record(id_='eval-a', **changes):
    return dict(id=id_, source_video_group='source-' + id_, signer_id=None,
                video_sha256=text_sha256(id_), publisher_split='val', bytes=100,
                reference_duration_ms=3000) | changes


class EvaluationSelectionTests(unittest.TestCase):
    def test_order_is_stable_without_reading_targets_or_model_predictions(self):
        records = [record(str(i)) for i in range(8)]
        first, _ = ordered_candidates(records, [], [], POLICY)
        second, _ = ordered_candidates(list(reversed([r | {'text': 'Different unreviewed annotation'} for r in records])), [], [], POLICY)
        self.assertEqual([r['id'] for r in first], [r['id'] for r in second])

    def test_prior_inspection_excludes_the_entire_source_video_group(self):
        exposed = record('old', source_video_group='shared-source')
        candidate = record('never-scored-sibling', source_video_group='shared-source')
        eligible, ledger = ordered_candidates([candidate], [], [exposed], POLICY)
        self.assertEqual(eligible, [])
        self.assertIn('previous_inspection_source_video', ledger[candidate['id']]['reasons'])

    def test_known_training_content_hash_blocks_a_renamed_copy(self):
        train = record('training', publisher_split='train')
        candidate = record('new-name', video_sha256=train['video_sha256'])
        eligible, ledger = ordered_candidates([candidate], [train], [], POLICY)
        self.assertFalse(eligible)
        self.assertIn('known_training_video_hash', ledger['new-name']['reasons'])

    def test_known_signer_overlap_is_excluded_but_unknown_is_never_invented(self):
        train = record('train', signer_id='person-1')
        candidates = [record('known', signer_id='person-1'), record('unknown')]
        eligible, ledger = ordered_candidates(candidates, [train], [], POLICY)
        self.assertEqual([r['id'] for r in eligible], ['unknown'])
        self.assertIsNone(eligible[0]['signer_id'])
        self.assertIn('known_training_known_signer', ledger['known']['reasons'])

    def test_invalid_split_duration_and_size_are_recorded_as_exclusions(self):
        candidate = record(publisher_split='train', reference_duration_ms=500, bytes=1001)
        eligible, ledger = ordered_candidates([candidate], [], [], POLICY)
        self.assertFalse(eligible)
        self.assertEqual(len(ledger[candidate['id']]['reasons']), 3)

    def test_duplicate_candidate_id_is_a_hard_error(self):
        with self.assertRaisesRegex(ValueError, 'unique'):
            ordered_candidates([record(), record()], [], [], POLICY)

    def test_second_source_video_copy_and_gross_duration_mismatch_are_flagged(self):
        selected = [record('first', source_video_group='same', bytes=900)]
        candidate = record('second', source_video_group='same', bytes=900)
        reasons = candidate_rejection(candidate, selected, {'last_pts_ms': 10000}, POLICY)
        self.assertIn('reserved_evaluation_source_video', reasons)
        self.assertIn('total_video_byte_budget', reasons)
        self.assertIn('reference_video_duration_disagreement', reasons)


class EvaluationFreezeTests(unittest.TestCase):
    def fixture(self, root):
        frozen = root / 'private-eval'; frozen.mkdir()
        (frozen / 'videos').mkdir(); (frozen / 'videos/eval.mp4').write_bytes(b'checked synthetic video fixture')
        ref = {'id': 'eval-a', 'text': 'Unreviewed reference.'}
        (frozen / 'references.private.jsonl').write_text(json.dumps(ref) + '\n')
        (frozen / 'policy.json').write_text('{}\n')
        item = record(signer_id='known-evaluation-signer', video_sha256=file_sha256(frozen / 'videos/eval.mp4'),
                      bytes=(frozen / 'videos/eval.mp4').stat().st_size, video_path='videos/eval.mp4',
                      reference_text_sha256=text_sha256(ref['text']))
        manifest = {'schema_version': 'neosignis.frozen-video-evaluation.v1', 'evaluation_id': 'test-freeze-v1',
                    'training_eligible': False, 'records': [item], 'artifacts': {
                        'references': {'path': 'references.private.jsonl', 'sha256': file_sha256(frozen / 'references.private.jsonl')},
                        'policy': {'path': 'policy.json', 'sha256': file_sha256(frozen / 'policy.json')}}}
        (frozen / 'manifest.json').write_text(json.dumps(manifest))
        lock = {'schema_version': 'neosignis.evaluation-reservation-lock.v1', 'evaluation_id': 'test-freeze-v1',
                'manifest_path': 'private-eval/manifest.json', 'manifest_sha256': file_sha256(frozen / 'manifest.json'),
                'reserved_records': guard_records([item])}
        path = root / 'reservation.lock.json'; path.write_text(json.dumps(lock))
        return path, frozen, item

    def test_snapshot_verifies_all_files_without_quality_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); lock, _, _ = self.fixture(root)
            result = verify_snapshot(lock, root)
            self.assertEqual(result['recordings'], 1)
            self.assertFalse(result['linguistic_review_completed'])
            self.assertFalse(result['signer_disjointness_verified'])
            self.assertFalse(result['training_eligible'])

    def test_evaluation_accessor_preserves_reference_and_verified_source_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); lock, _, _ = self.fixture(root)
            data = FrozenEvaluationSet(lock, root)
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0].reference, 'Unreviewed reference.')
            self.assertEqual(data[0].read_video(), b'checked synthetic video fixture')

    def test_evaluation_accessor_rejects_fitting_and_tuning_usage(self):
        for usage in ('training', 'tuning', 'inspection'):
            with self.subTest(usage=usage), self.assertRaisesRegex(ValueError, 'evaluation only'):
                FrozenEvaluationSet('not-read.lock.json', '.', usage=usage)

    def test_video_changed_after_loading_is_rejected_at_consumption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); lock, frozen, _ = self.fixture(root)
            data = FrozenEvaluationSet(lock, root)
            (frozen / 'videos/eval.mp4').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'changed'): data[0].read_video()

    def test_media_reference_and_policy_changes_are_detected(self):
        for filename in ('videos/eval.mp4', 'references.private.jsonl', 'policy.json'):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); lock, frozen, _ = self.fixture(root)
                (frozen / filename).write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'changed'): verify_snapshot(lock, root)

    def test_manifest_changes_and_lock_identity_replacements_are_detected(self):
        for change_manifest in (True, False):
            with self.subTest(change_manifest=change_manifest), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); lock, frozen, _ = self.fixture(root)
                if change_manifest:
                    (frozen / 'manifest.json').write_text('{}')
                else:
                    value = json.loads(lock.read_text()); value['reserved_records'][0]['id'] = 'different'
                    lock.write_text(json.dumps(value))
                with self.assertRaises(ValueError): verify_snapshot(lock, root)

    def test_fitting_guard_rejects_id_group_hash_and_known_signer_overlap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); lock, _, reserved = self.fixture(root)
            for field in ('id', 'source_video_group', 'video_sha256', 'signer_id'):
                candidate = record('new-training-example', publisher_split='train')
                candidate[field] = reserved[field]
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'intersects frozen evaluation'):
                    assert_fitting_excludes_evaluation([candidate], lock, root)

    def test_fitting_guard_never_opens_gold_references(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); lock, frozen, _ = self.fixture(root)
            (frozen / 'references.private.jsonl').unlink()
            result = assert_fitting_excludes_evaluation([record('separate-training')], lock, root)
            self.assertFalse(result['evaluation_references_opened'])
            self.assertFalse(result['signer_disjointness_verified'])

    def test_frozen_media_cannot_escape_through_a_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); lock, frozen, _ = self.fixture(root)
            path = frozen / 'videos/eval.mp4'; outside = root / 'outside.mp4'
            path.rename(outside); path.symlink_to(outside)
            with self.assertRaisesRegex(ValueError, 'escaped'): verify_snapshot(lock, root)


@unittest.skipUnless(importlib.util.find_spec('torch'), 'Optional training CLI boundary check')
class TrainingReservationBoundaryTests(unittest.TestCase):
    def test_overlap_stops_before_weights_or_optimizer_and_before_run_creation(self):
        script = Path(__file__).resolve().parents[1] / 'scripts/data/train_asl_adapter.py'
        spec = importlib.util.spec_from_file_location('training_reservation_cli_test', script)
        cli = importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        for rejected_check in (1, 2):
            with self.subTest(rejected_check=rejected_check), tempfile.TemporaryDirectory() as tmp:
                train = Mock(records=[record('train', publisher_split='train')])
                val = Mock(records=[record('development')])
                output = Path(tmp) / 'never-created'
                checks = [ValueError('frozen overlap')] if rejected_check == 1 else [{}, ValueError('frozen overlap')]
                with patch.object(sys, 'argv', ['train_asl_adapter.py', '--output', str(output)]), \
                        patch.object(cli, 'PreparedPoseDataset', side_effect=[train, val]), \
                        patch.object(cli, 'assert_fitting_excludes_evaluation', side_effect=checks), \
                        patch.object(cli, 'load_unisign') as load:
                    with self.assertRaisesRegex(ValueError, 'frozen overlap'): cli.main()
                load.assert_not_called(); self.assertFalse(output.exists())


if __name__ == '__main__': unittest.main()
