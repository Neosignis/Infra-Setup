import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from neosignis.training.popsign_model import FAMILY, LABELS, PopSignBackend, checked_records


class PopSignDataGuardTests(unittest.TestCase):
    def dataset(self, root):
        records = []
        for split in ('train', 'val'):
            for label in LABELS:
                data = f'{split}-{label}'.encode()
                path = root / f'{split}-{label}.mp4'
                path.write_bytes(data)
                records.append({'id': f'popsign-v1-{split}-{label}', 'path': path.name,
                                'publisher_split': split, 'label': label, 'bytes': len(data),
                                'sha256': hashlib.sha256(data).hexdigest()})
        manifest = {'dataset': 'popsign_v1_0', 'category': 'game', 'published_license': 'CC BY 4.0',
                    'status': 'selected_original_videos_downloaded', 'records': records}
        (root / 'manifest.json').write_text(json.dumps(manifest))
        return manifest

    def test_only_pop_sign_with_both_original_partitions_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = self.dataset(root)
            self.assertEqual(len(checked_records(root)), 6)
            manifest['dataset'] = 'how2sign'
            (root / 'manifest.json').write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, 'PopSign'):
                checked_records(root)

    def test_modified_video_and_exact_split_leakage_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = self.dataset(root)
            (root / 'train-hello.mp4').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'changed'):
                checked_records(root)
            manifest = self.dataset(root)
            train, val = manifest['records'][0], manifest['records'][3]
            (root / val['path']).write_bytes((root / train['path']).read_bytes())
            val.update(bytes=train['bytes'], sha256=train['sha256'])
            (root / 'manifest.json').write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, 'overlap'):
                checked_records(root)

    def test_failed_validation_and_old_checkpoint_cannot_enable_camera_backend(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'how2sign_pose_only_slt.pth').write_bytes(b'legacy')
            backend = PopSignBackend(root)
            self.assertFalse(backend.available())
            (root / 'model.json').write_text(json.dumps({
                'model_family': FAMILY, 'pilot_validation_gate_passed': False}))
            self.assertFalse(backend.available())
            self.assertEqual(backend.availability_reason(), 'pilot_validation_failed')


@unittest.skipUnless(importlib.util.find_spec('torch') and importlib.util.find_spec('av'), 'Optional local ML runtime')
class PopSignRuntimeTests(unittest.TestCase):
    def test_gradient_step_and_strict_checkpoint_roundtrip_without_pretraining(self):
        import torch
        from neosignis.training.popsign_model import make_model, load_checkpoint, sha256
        torch.set_num_threads(2)
        torch.manual_seed(42)
        model = make_model()
        x = torch.randn(2, 16, 3, 64, 64)
        before = model.classifier.weight.detach().clone()
        optimizer = torch.optim.Adam(model.parameters(), lr=.003)
        loss = torch.nn.functional.cross_entropy(model(x), torch.tensor([0, 2]))
        loss.backward()
        self.assertIsNotNone(model.encoder[0].weight.grad)
        self.assertIsNotNone(model.temporal.weight_ih_l0.grad)
        optimizer.step()
        self.assertFalse(torch.equal(before, model.classifier.weight))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            torch.save(model.state_dict(), root / 'model.pt')
            config = {'model_family': FAMILY, 'labels': list(LABELS),
                      'initialization': 'random_no_pretrained_weights',
                      'training_dataset': 'popsign_v1_0', 'pretrained_dependencies': [],
                      'checkpoint_sha256': sha256(root / 'model.pt'), 'pilot_validation_gate_passed': True}
            (root / 'model.json').write_text(json.dumps(config))
            restored, _ = load_checkpoint(root)
            torch.testing.assert_close(restored(x), model.eval()(x))
            self.assertTrue(PopSignBackend(root).available())
            config['pretrained_dependencies'] = ['unisign']
            (root / 'model.json').write_text(json.dumps(config))
            self.assertFalse(PopSignBackend(root).available())
            with self.assertRaisesRegex(ValueError, 'scratch checkpoint'):
                load_checkpoint(root)

    def test_video_preprocessing_spans_whole_clip_and_preserves_shape(self):
        import av
        from neosignis.training.popsign_model import decode_rgb, tensorize
        payload = io.BytesIO()
        with av.open(payload, 'w', format='mp4') as video:
            stream = video.add_stream('mpeg4', rate=24)
            stream.width, stream.height, stream.pix_fmt = 32, 48, 'yuv420p'
            for i in range(24):
                frame = av.VideoFrame.from_ndarray(np.full((48, 32, 3), i * 10, np.uint8), format='rgb24')
                for packet in stream.encode(frame):
                    video.mux(packet)
            for packet in stream.encode():
                video.mux(packet)
        images, details = decode_rgb(payload.getvalue())
        self.assertEqual(images.shape, (16, 64, 64, 3))
        self.assertEqual(details['sampled_frame_indices'][0], 0)
        self.assertEqual(details['sampled_frame_indices'][-1], 23)
        self.assertEqual(tuple(tensorize(images).shape), (16, 3, 64, 64))
        self.assertGreater(details['duration_ms'], 900)


if __name__ == '__main__':
    unittest.main()
