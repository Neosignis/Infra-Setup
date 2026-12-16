"""Synthetic media verifies diagnostic alignment mechanics, not ASL meaning."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

from neosignis.training.alignment import compare_poses, inspect_video, make_review_video
from neosignis.training.prepared import IndexedPoseUtterance


def pose(frames=4):
    raw = np.full((frames, 133, 3), .5, dtype=np.float32)
    raw[:, :, 2] = 1.1
    raw[:, 5, 0], raw[:, 6, 0] = .3, .7
    return IndexedPoseUtterance('review-fixture', 'Unreviewed example.', 'train', raw.reshape(frames, 399),
                                 np.ones((frames, 399), dtype=np.bool_), np.arange(frames, dtype=np.int64))


class PoseDiagnosticTests(unittest.TestCase):
    def test_same_pose_is_zero_disagreement_not_language_approval(self):
        sample = pose()
        result = compare_poses(sample.features[0], sample.features[0], 320, 240)
        for part in result.values(): self.assertEqual(part['median_distance_image_diagonal'], 0)
        self.assertEqual(result['left_hand']['jointly_visible'], 21)

    def test_distance_is_scaled_by_actual_image_diagonal(self):
        a = pose().features[0].reshape(133, 3); b = a.copy(); b[:, 0] += 20 / 320
        result = compare_poses(a, b, 320, 240)
        self.assertAlmostEqual(result['body']['median_distance_image_diagonal'], 20 / 400, places=6)

    def test_missing_observations_are_unavailable_not_zero_error(self):
        a = pose().features[0]; b = np.zeros_like(a)
        result = compare_poses(a, b, 320, 240)
        self.assertIsNone(result['left_hand']['median_distance_image_diagonal'])
        self.assertEqual(result['left_hand']['jointly_visible'], 0)
        b[0] = np.nan
        with self.assertRaises(ValueError): compare_poses(a, b, 320, 240)


@unittest.skipUnless(importlib.util.find_spec('av') and importlib.util.find_spec('cv2'), 'Optional media review tests')
class ReviewMediaTests(unittest.TestCase):
    def source(self, root, *, width=160, height=120):
        import av
        from fractions import Fraction
        path = Path(root) / 'source.mp4'
        with av.open(path, 'w') as container:
            stream = container.add_stream('libx264', rate=25)
            stream.width, stream.height, stream.pix_fmt = width, height, 'yuv420p'
            stream.codec_context.time_base = Fraction(1, 1000)
            for stamp in (0, 40, 100, 160):
                frame = av.VideoFrame.from_ndarray(np.full((height, width, 3), 80, dtype=np.uint8), format='bgr24')
                frame.pts, frame.time_base = stamp, Fraction(1, 1000)
                for packet in stream.encode(frame): container.mux(packet)
            for packet in stream.encode(): container.mux(packet)
        return path

    def test_overlay_keeps_all_frames_irregular_pts_and_original_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.source(tmp); before = hashlib.sha256(path.read_bytes()).hexdigest()
            info = inspect_video(path)
            self.assertEqual(info['frames'], 4)
            result = make_review_video(path, pose(), Path(tmp) / 'review.mp4')
            np.testing.assert_allclose(inspect_video(Path(tmp) / 'review.mp4')['timestamps_ms'], info['timestamps_ms'], atol=.1)
            self.assertTrue(result['pose_frame_count_matches'])
            self.assertTrue(result['derived_frame_count_and_pts_checked'])
            self.assertFalse(result['video_pose_alignment_approved'])
            self.assertFalse(result['linguistic_review_completed'])
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)
            self.assertTrue(Path(result['thumbnail']).is_file())

    def test_count_mismatch_is_flagged_without_cropping_source_or_inventing_poses(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.source(tmp)
            result = make_review_video(source, pose(3), Path(tmp) / 'review.mp4')
            self.assertEqual(result['frames'], 4)
            self.assertEqual(result['pose_frames'], 3)
            self.assertIn('source_pose_frame_count_differs', result['engineering_review_flags'])
            self.assertIn('stored_indices_do_not_cover_source_exactly', result['engineering_review_flags'])
            self.assertEqual(inspect_video(Path(tmp) / 'review.mp4')['frames'], 4)

    def test_large_source_can_produce_wider_taller_review_without_relaxing_source_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.source(tmp, width=1000, height=1080)
            output = Path(tmp) / 'review.mp4'
            result = make_review_video(source, pose(), output)
            self.assertTrue(result['derived_frame_count_and_pts_checked'])
            with self.assertRaisesRegex(ValueError, 'bounds'): inspect_video(output)
            derived = inspect_video(output, max_width=2000, max_height=1128)
            self.assertEqual((derived['width'], derived['height'], derived['frames']), (2000, 1128, 4))

    def test_decode_budget_and_source_overwrite_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.source(tmp)
            with self.assertRaisesRegex(ValueError, 'bounds'): inspect_video(source, max_frames=2)
            with self.assertRaisesRegex(ValueError, 'preserve'): make_review_video(source, pose(), source)


class ReviewPacketTests(unittest.TestCase):
    def cli(self):
        path = Path(__file__).resolve().parents[1] / 'scripts/data/prepare_alignment_review.py'
        spec = importlib.util.spec_from_file_location('alignment_review_cli_test', path)
        cli = importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        return cli

    def test_html_escapes_supplied_text_and_keeps_reference_inside_reveal(self):
        cli = self.cli()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'review.html'
            record = {'id': 'test', 'reference': '<script>untrusted</script>', 'review_flags': [],
                      'technical': {'frames': 4, 'pose_frames': 4}, 'thumbnail': 'thumb.jpg',
                      'source_video': 'source.mp4', 'review_video': 'review.mp4'}
            cli.write_review_page(path, [record])
            page = path.read_text()
            self.assertIn('&lt;script&gt;untrusted&lt;/script&gt;', page)
            self.assertNotIn('<script>untrusted</script>', page)
            self.assertIn('<summary>Show supplied English reference</summary>', page)
            self.assertNotIn('fetch(', page)
            self.assertIn('automatic_training_promotion:false', page)
            self.assertIn('1 prepared training examples.', page)
            self.assertNotIn('Eight exact examples', page)

    def test_expanded_selection_preserves_recorded_fitting_ids_and_order(self):
        cli = self.cli()
        dataset = Mock(records=[{'id': 'b', 'publisher_split': 'train'}, {'id': 'a', 'publisher_split': 'train'}])
        run = {'training_ids': ['a']}
        self.assertEqual(cli.select_review_ids(dataset, run, 'experiment'), ['a'])
        self.assertEqual(cli.select_review_ids(dataset, run, 'all-prepared'), ['b', 'a'])
        self.assertEqual(run, {'training_ids': ['a']})

    def test_expanded_selection_rejects_validation_data_and_duplicate_ids(self):
        cli = self.cli()
        for records in ([{'id': 'a', 'publisher_split': 'val'}],
                        [{'id': 'a', 'publisher_split': 'train'}] * 2):
            with self.subTest(records=records), self.assertRaises(ValueError):
                cli.select_review_ids(Mock(records=records), {'training_ids': ['a']}, 'all-prepared')

    def test_source_reuse_checks_bytes_and_revision_before_any_network_access(self):
        cli = self.cli()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); prior = root / 'prior'; prior.mkdir()
            receipt = {'repo': cli.REPO, 'revision': '0' * 40, 'clips': []}
            (prior / 'acquisition.json').write_text(json.dumps(receipt))
            with patch.object(cli.urllib.request, 'urlopen', side_effect=AssertionError('No network')):
                with self.assertRaisesRegex(ValueError, 'different publisher revision'):
                    cli.download_sources({'training_ids': ['a']}, root, reuse_roots=[prior])

    def source_fixture(self, cli, root, *, wrong_crc=False):
        import zlib
        prior = root / 'prior'; (prior / 'source-clips').mkdir(parents=True)
        payload = b'preserved source bytes'
        (prior / 'source-clips/a.mp4').write_bytes(payload)
        record = {'id': 'a', 'member': 'crop_train/a.mp4', 'path': 'source-clips/a.mp4',
                  'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest(),
                  'zip_crc32': zlib.crc32(payload) + int(wrong_crc)}
        (prior / 'acquisition.json').write_text(json.dumps({'repo': cli.REPO, 'revision': cli.REVISION, 'clips': [record]}))
        return prior, payload

    def mocked_archive(self, cli, payload):
        from zipfile import ZipFile
        buffer = io.BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('crop_train/a.mp4', payload)
            archive.writestr('crop_train/b.mp4', b'new publisher source bytes')
        class Reader(io.BytesIO):
            def __init__(self, parts, **kwargs):
                super().__init__(buffer.getvalue())
                self.transferred = 1234
                self.budget = kwargs['budget_bytes']
        metadata = {'sha': cli.REVISION, 'siblings': [
            {'rfilename': f'how2sign_rgb_format.zip.a{letter}', 'size': 1000} for letter in 'abcde']}
        return Reader, json.dumps(metadata).encode()

    def test_expansion_reuses_checked_source_and_downloads_only_missing_clip(self):
        cli = self.cli()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); prior, payload = self.source_fixture(cli, root)
            output = root / 'expanded'; output.mkdir()
            reader, metadata = self.mocked_archive(cli, payload)
            with patch.object(cli.urllib.request, 'urlopen', return_value=io.BytesIO(metadata)), \
                    patch.object(cli, 'MultipartRangeReader', reader):
                receipt = cli.download_sources({'training_ids': ['a', 'b']}, output, reuse_roots=[prior],
                                               transfer_limit_bytes=64 * 1024**2)
            self.assertEqual(receipt['reused_clips'], 1)
            self.assertEqual(receipt['downloaded_clips'], 1)
            self.assertEqual(receipt['transfer_limit_bytes'], 64 * 1024**2)
            self.assertEqual((output / 'source-clips/a.mp4').read_bytes(), payload)
            self.assertEqual((prior / 'source-clips/a.mp4').read_bytes(), payload)
            with patch.object(cli.urllib.request, 'urlopen', side_effect=AssertionError('Completed packet must reuse locally')):
                self.assertEqual(cli.download_sources({'training_ids': ['a', 'b']}, output), receipt)

    def test_cached_source_must_match_pinned_archive_crc(self):
        cli = self.cli()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); prior, payload = self.source_fixture(cli, root, wrong_crc=True)
            output = root / 'expanded'; output.mkdir()
            reader, metadata = self.mocked_archive(cli, payload)
            with patch.object(cli.urllib.request, 'urlopen', return_value=io.BytesIO(metadata)), \
                    patch.object(cli, 'MultipartRangeReader', reader):
                with self.assertRaisesRegex(ValueError, 'pinned archive member'):
                    cli.download_sources({'training_ids': ['a']}, output, reuse_roots=[prior])
            self.assertFalse((output / 'source-clips/a.mp4').exists())

    def test_changed_existing_source_is_rejected_before_network_access(self):
        cli = self.cli()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / 'source-clips').mkdir(); (root / 'source-clips/a.mp4').write_bytes(b'changed')
            receipt = {'repo': cli.REPO, 'revision': cli.REVISION,
                       'clips': [{'id': 'a', 'path': 'source-clips/a.mp4', 'sha256': 'a' * 64}]}
            (root / 'acquisition.json').write_text(json.dumps(receipt))
            with patch.object(cli.urllib.request, 'urlopen', side_effect=AssertionError('No network for checked local source')):
                with self.assertRaisesRegex(ValueError, 'differs'): cli.download_sources({'training_ids': ['a']}, root)

    def test_bundle_includes_only_declared_artifacts_and_verifies_crc(self):
        from zipfile import ZipFile
        cli = self.cli()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'packet'; root.mkdir()
            for name in ('README.txt', 'review.html', 'review-sheet.csv', 'contact-sheet.jpg', 'review-manifest.json', 'acquisition.json',
                         'source-clips/source.mp4', 'overlays/review.mp4', 'overlays/thumb.jpg'):
                path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b'fixture bytes')
            (root / 'unrelated-private-note.txt').write_text('Do not bundle')
            records = [{'source_video': 'source-clips/source.mp4', 'review_video': 'overlays/review.mp4', 'thumbnail': 'overlays/thumb.jpg'}]
            result = cli.bundle_packet(root, records)
            self.assertTrue(result['zip_crc_checked'])
            self.assertEqual(result['files'], 9)
            with ZipFile(result['path']) as archive:
                self.assertNotIn('packet/unrelated-private-note.txt', archive.namelist())
                self.assertEqual(archive.read('packet/source-clips/source.mp4'), b'fixture bytes')


if __name__ == '__main__': unittest.main()
