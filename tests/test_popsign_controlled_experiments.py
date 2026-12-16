import hashlib
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

from neosignis.training.classification_metrics import classification_metrics
from neosignis.training.popsign_model import PopSignBackend, decode_rgb, make_model
from neosignis.training.vocabulary_experiment import FAMILY, feature_batch, load_checkpoint


class ClassificationMetricsTests(unittest.TestCase):
    def test_missing_predictions_still_count_in_macro_f1(self):
        result = classification_metrics([0, 0, 1, 1, 2, 2], [0, 0, 0, 0, 2, 2], ['a', 'b', 'c'])
        self.assertEqual(result['confusion_matrix_actual_rows_predicted_columns'], [[2, 0, 0], [2, 0, 0], [0, 0, 2]])
        self.assertAlmostEqual(result['accuracy'], 2 / 3)
        self.assertAlmostEqual(result['macro_f1'], 5 / 9)
        self.assertEqual(result['per_class'][1]['precision'], 0)
        self.assertEqual(result['per_class'][1]['recall'], 0)
        self.assertEqual(result['per_class'][1]['support'], 2)

    def test_same_task_majority_baseline_is_not_three_class_accuracy(self):
        actual = [i for i in range(15) for _ in range(4)]
        result = classification_metrics(actual, [0] * 60, [str(i) for i in range(15)])
        self.assertEqual(result['correct'], 4)
        self.assertAlmostEqual(result['accuracy'], 1 / 15)
        self.assertAlmostEqual(result['macro_f1'], 1 / 120)
        for actual, predicted in [([], []), ([0], [2]), ([0], [])]:
            with self.assertRaises(ValueError):
                classification_metrics(actual, predicted, ['a', 'b'])


class ControlledInputTests(unittest.TestCase):
    def test_motion_removes_static_appearance_and_preserves_time_direction(self):
        static = np.full((1, 16, 64, 64, 3), 80, dtype=np.uint8)
        self.assertTrue(torch.equal(feature_batch(static, [0], 'temporal_difference'), torch.zeros(1, 16, 3, 64, 64)))
        frames = np.stack([np.full((64, 64, 3), i * 10, np.uint8) for i in range(16)])[None]
        before = frames.copy()
        motion = feature_batch(frames, [0], 'temporal_difference')
        self.assertTrue(torch.equal(motion[:, 0], torch.zeros_like(motion[:, 0])))
        self.assertGreater(float(motion[:, 1:].min()), 0)
        self.assertTrue(np.array_equal(before, frames))
        with self.assertRaises(ValueError):feature_batch(frames, [0], 'unknown')

    def test_higher_resolution_keeps_whole_clip_and_aspect_ratio(self):
        import av
        payload = io.BytesIO()
        with av.open(payload, 'w', format='mp4') as video:
            stream = video.add_stream('mpeg4', rate=24)
            stream.width, stream.height, stream.pix_fmt = 32, 48, 'yuv420p'
            for i in range(12):
                for packet in stream.encode(av.VideoFrame.from_ndarray(np.full((48, 32, 3), i * 15, np.uint8), format='rgb24')):
                    video.mux(packet)
            for packet in stream.encode():video.mux(packet)
        images, detail = decode_rgb(payload.getvalue(), side=128)
        self.assertEqual(images.shape, (16, 128, 128, 3))
        self.assertEqual(detail['sampled_frame_indices'][0], 0)
        self.assertEqual(detail['sampled_frame_indices'][-1], 11)
        self.assertTrue(np.all(images[:, :, :20] == 127))
        self.assertEqual(decode_rgb(payload.getvalue())[0].shape, (16, 64, 64, 3))
        with self.assertRaises(ValueError):decode_rgb(payload.getvalue(), side=1000)

    def test_checkpoint_roundtrip_stays_outside_call_backend(self):
        torch.set_num_threads(2)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            model = make_model(label_count=15).eval()
            torch.save(model.state_dict(), root / 'model.pt')
            config = {'model_family': FAMILY, 'labels': [str(i) for i in range(15)], 'frames': 16, 'side': 128,
                      'representation': 'rgb', 'initialization': 'random_no_pretrained_weights',
                      'training_dataset': 'popsign_v1_0', 'pretrained_dependencies': [],
                      'checkpoint_sha256': hashlib.sha256((root / 'model.pt').read_bytes()).hexdigest(),
                      'pilot_validation_gate_passed': True, 'quality_validated': False}
            (root / 'model.json').write_text(json.dumps(config))
            restored, _ = load_checkpoint(root)
            x = torch.zeros(1, 16, 3, 128, 128)
            torch.testing.assert_close(restored(x), model(x))
            self.assertFalse(PopSignBackend(root).available())
            (root / 'model.pt').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'pinned controlled'):
                load_checkpoint(root)

    def test_short_controlled_training_run_has_separate_validation_and_roundtrip(self):
        path = Path(__file__).resolve().parents[1] / 'scripts/data/run_popsign_vocabulary_experiments.py'
        spec = importlib.util.spec_from_file_location('controlled_runner', path)
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        previous = torch.are_deterministic_algorithms_enabled()
        try:
            with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
                root = Path(temp)
                (root / 'manifest.json').write_text('{"fixture":true}')
                labels = ['a', 'b']
                records = [{'id': str(i), 'label': labels[i % 2], 'publisher_split': 'train' if i < 2 else 'val'} for i in range(4)]
                images = np.random.default_rng(7).integers(0, 256, size=(4, 16, 128, 128, 3), dtype=np.uint8)
                report = runner.train_variant(images, records, labels, root, root / 'model', 'temporal_difference', 1)
                self.assertEqual(report['training_ids'], ['0', '1'])
                self.assertEqual(report['validation_ids'], ['2', '3'])
                self.assertEqual(report['test_examples_used'], 0)
                self.assertTrue(report['checkpoint_roundtrip_passed'])
                self.assertGreater(report['changed_parameter_tensors'], 0)
                self.assertIn('macro_f1', report['after']['validation'])
                self.assertFalse(report['production_promotion'])
        finally:
            torch.use_deterministic_algorithms(previous)
