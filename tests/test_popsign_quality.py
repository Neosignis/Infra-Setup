import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
import json
import hashlib
from contextlib import redirect_stdout
from unittest.mock import patch

import numpy as np


spec = importlib.util.spec_from_file_location(
    'popsign_quality', Path(__file__).resolve().parents[1] / 'scripts/data/check_popsign_quality.py')


@unittest.skipUnless(importlib.util.find_spec('av'), 'Optional video QA runtime')
class PopSignVideoQualityTests(unittest.TestCase):
    def test_fitting_only_checks_do_not_open_or_require_test_videos(self):
        from neosignis.training.popsign_data import filename_identity, reserved_record, file_hash
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            root, records = Path(directory), []
            for split, participant in [('train', '8000'), ('val', '8001'), ('test', '8002')]:
                for label in ('hello', 'yes', 'no'):
                    name = f'{label}/4a.{participant}-{label}-2026_01_01_01_01_01.000-0.mp4'
                    data = (split + label).encode(); path = f'{split}-{label}.mp4'
                    if split != 'test': (root / path).write_bytes(data)
                    records.append({'id': split + label, 'path': path, 'label': label, 'publisher_split': split,
                                    'source_member': name, 'sha256': hashlib.sha256(data).hexdigest(),
                                    'bytes': len(data), **filename_identity(name, label)})
            lock = {'status': 'reserved_no_model_evaluation', 'reserved_records': [reserved_record(r) for r in records if r['publisher_split'] == 'test']}
            (root / 'test-lock.json').write_text(json.dumps(lock))
            (root / 'manifest.json').write_text(json.dumps({'status': 'selected_original_videos_downloaded',
                'records': records, 'test_lock_sha256': file_hash(root / 'test-lock.json')}))
            def fake_decode(path):
                return {'perceptual_fingerprint': '00' * 8, 'decoded_thumbnail_sequence_sha256': file_hash(path)}, np.zeros((3, 128, 96, 3), dtype=np.uint8)
            with patch('sys.argv', ['check', '--data', str(root), '--fitting-only']), patch.object(module, 'decode_check', side_effect=fake_decode) as decode, redirect_stdout(io.StringIO()):
                module.main()
            self.assertEqual(decode.call_count, 6)
            self.assertTrue(all('test-' not in call.args[0].name for call in decode.call_args_list))
            report = json.loads((root / 'quality-report.json').read_text())
            self.assertEqual(report['test_video_files_opened'], 0)
            self.assertEqual(report['scope'], 'train_val_only')

    def test_full_decode_preserves_portrait_aspect_ratio_in_review_frames(self):
        import av
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        payload = io.BytesIO()
        with av.open(payload, 'w', format='mp4') as video:
            stream = video.add_stream('mpeg4', rate=24)
            stream.width, stream.height, stream.pix_fmt = 100, 200, 'yuv420p'
            for i in range(24):
                pixels = np.full((200, 100, 3), (30 + i, 80, 140), dtype=np.uint8)
                for packet in stream.encode(av.VideoFrame.from_ndarray(pixels, format='rgb24')):
                    video.mux(packet)
            for packet in stream.encode():
                video.mux(packet)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'portrait.mp4'
            path.write_bytes(payload.getvalue())
            details, frames = module.decode_check(path)
        self.assertEqual(details['frames'], 24)
        self.assertEqual((details['width'], details['height']), (100, 200))
        self.assertAlmostEqual(details['duration_s'], 23 / 24)
        self.assertEqual(frames.shape, (3, 128, 96, 3))
        self.assertTrue(np.all(frames[:, :, :16] == 127))
        self.assertTrue(np.all(frames[:, :, -16:] == 127))
        self.assertFalse(details['hand_face_body_framing_verified'])


if __name__ == '__main__':
    unittest.main()
