import hashlib
import io
import json
from pathlib import Path
from contextlib import redirect_stdout
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/data'))
from download_popsign_vocabulary import select_members
import download_popsign_vocabulary as acquisition
from neosignis.training.popsign_data import file_hash, filename_identity
from neosignis.training.popsign_vocabulary import SCHEMA, checked_vocabulary_records


class VocabularyTests(unittest.TestCase):
    def test_publisher_done_suffix_preserves_identity(self):
        name = '4a.7007-thankyou-2022_12_16_12_46_04.844-0.mp4'
        self.assertEqual(filename_identity(name, 'thankyou'),
                         filename_identity(name.replace('.mp4', '-done.mp4'), 'thankyou'))

    def fixture(self, root):
        labels = ['water', 'please']
        (root / 'provenance').mkdir()
        records, reserved, metadata_hashes = [], [], {}
        for label in labels:
            mapping = {}
            for split, participant in [('train', '4a.8001'), ('val', '4a.8002'), ('test', '4a.8003')]:
                name = f'{participant}-{label}-2023_01_02_10_00_00.123-0.mp4'
                identity = filename_identity(name, label)
                mapping[split] = {'orig_name': {'0': name}}
                if split == 'test':
                    reserved.append({'label': label, 'source_member': name, **identity})
                    continue
                payload = f'{label}-{split}'.encode()
                path = f'{label}-{split}.mp4'
                (root / path).write_bytes(payload)
                records.append({'id': path, 'path': path, 'label': label, 'publisher_split': split,
                                'source_member': f'{label}/{name}', **identity,
                                'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()})
            page = root / 'provenance' / f'{label}.html'
            page.write_text("sourceMap=JSON.parse('" + json.dumps(mapping) + "')")
            metadata_hashes[label] = file_hash(page)
        lock_path = root / 'test-metadata-lock.json'
        lock_path.write_text(json.dumps({'status': 'publisher_metadata_reserved_no_video_acquired',
                                        'labels': labels, 'reserved_records': reserved}))
        manifest = {'schema_version': SCHEMA, 'dataset': 'popsign_v1_0', 'category': 'game',
                    'published_license': 'CC BY 4.0', 'status': 'selected_original_videos_downloaded',
                    'labels': labels, 'metadata_sha256': metadata_hashes,
                    'test_metadata_lock_sha256': file_hash(lock_path), 'records': records,
                    'clips_per_label': {'train': 1, 'val': 1}}
        (root / 'manifest.json').write_text(json.dumps(manifest))
        return manifest

    def test_multiword_loader_needs_no_test_video(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.fixture(root)
            self.assertEqual(len(checked_vocabulary_records(root)), 4)
            self.assertFalse((root / 'videos/test').exists())
            (root / 'water-train.mp4').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'video changed'):
                checked_vocabulary_records(root)

    def test_changed_lock_or_metadata_rejected(self):
        for item in ('test-metadata-lock.json', 'provenance/water.html'):
            with self.subTest(item=item), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                self.fixture(root)
                (root / item).write_text('{}')
                with self.assertRaisesRegex(ValueError, 'changed'):
                    checked_vocabulary_records(root)

    def test_test_partition_cannot_enter_fitting_even_with_valid_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = self.fixture(root)
            manifest['records'][0]['publisher_split'] = 'test'
            (root / 'manifest.json').write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, 'fitting partition'):
                checked_vocabulary_records(root)

    def test_multiword_training_roundtrip_is_separate_from_call_checkpoint(self):
        import av
        import numpy as np
        import train_popsign_pilot as trainer
        from neosignis.training.popsign_model import PopSignBackend, load_checkpoint
        from neosignis.training.popsign_vocabulary import MODEL_FAMILY
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root, output = base / 'data', base / 'model'
            root.mkdir()
            manifest = self.fixture(root)
            for n, record in enumerate(manifest['records']):
                path = root / record['path']
                with av.open(path, 'w', format='mp4') as video:
                    stream = video.add_stream('mpeg4', rate=24)
                    stream.width, stream.height, stream.pix_fmt = 32, 48, 'yuv420p'
                    for i in range(12):
                        pixels = np.full((48, 32, 3), (n * 40 + i * 7) % 255, np.uint8)
                        for packet in stream.encode(av.VideoFrame.from_ndarray(pixels, format='rgb24')):
                            video.mux(packet)
                    for packet in stream.encode():
                        video.mux(packet)
                record.update(bytes=path.stat().st_size, sha256=file_hash(path))
            (root / 'manifest.json').write_text(json.dumps(manifest))
            argv = ['trainer', '--vocabulary', '--data', str(root), '--output', str(output), '--epochs', '1']
            with patch.object(sys, 'argv', argv), redirect_stdout(io.StringIO()):
                trainer.main()
            report = json.loads((output / 'report.json').read_text())
            self.assertEqual(report['model']['model_family'], MODEL_FAMILY)
            self.assertEqual(report['model']['labels'], ['water', 'please'])
            self.assertEqual(report['training_examples'], 2)
            self.assertEqual(report['validation_examples'], 2)
            self.assertEqual(len(report['after']['validation']['confusion_matrix_actual_rows_predicted_columns']), 2)
            self.assertTrue(report['checkpoint_roundtrip_passed'])
            self.assertEqual(report['test_examples_used'], 0)
            self.assertFalse(report['production_promotion'])
            self.assertFalse(PopSignBackend(output).available())
            with self.assertRaisesRegex(ValueError, 'scratch checkpoint'):
                load_checkpoint(output)

    def test_selection_skips_repeated_people_and_rejects_unknown_metadata(self):
        metadata, buffer = {}, io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w') as archive:
            for participant, segment in [('4a.8001', 0), ('4a.8001', 1), ('4a.8002', 0)]:
                name = f'{participant}-water-2023_01_02_10_00_00.123-{segment}.mp4'
                metadata[name] = filename_identity(name, 'water')
                member = tarfile.TarInfo('water/' + name)
                member.size = 16
                archive.addfile(member, io.BytesIO(b'x' * 16))
        rows = select_members(io.BytesIO(buffer.getvalue()), 'water', metadata, 2)
        self.assertEqual([r['signer_id'] for r in rows], ['4a.8001', '4a.8002'])
        with self.assertRaisesRegex(ValueError, 'official metadata'):
            select_members(io.BytesIO(buffer.getvalue()), 'water', {}, 1)

    def test_acquisition_and_resume_never_request_test_archives(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            parent = root / 'parent'
            parent.mkdir()
            self.fixture(parent)
            original = file_hash(parent / 'manifest.json')
            for name in ('CC-BY-4.0.html', 'publisher-data-card.html', 'sources.json'):
                (parent / 'provenance' / name).write_text('fixture')
            pages, archives = {}, {}
            for label in ('water', 'please'):
                mapping = {}
                for split, prefix, count in [('train', '80', 8), ('val', '81', 4), ('test', '82', 1)]:
                    buffer = io.BytesIO()
                    names = []
                    with tarfile.open(fileobj=buffer, mode='w') as archive:
                        for i in range(count):
                            name = f'4a.{prefix}{i:02}-{label}-2023_01_02_10_00_00.123-0.mp4'
                            names.append(name)
                            body = b'\x00\x00\x00\x18ftyp' + f'{label}-{split}-{i}'.encode()
                            member = tarfile.TarInfo(f'{label}/{name}')
                            member.size = len(body)
                            archive.addfile(member, io.BytesIO(body))
                    mapping[split] = {'orig_name': dict(enumerate(names))}
                    archives[split, label] = buffer.getvalue()
                pages[label] = ("sourceMap=JSON.parse('" + json.dumps(mapping) + "')").encode()
            urls = []
            class Reader(io.BytesIO):
                def __init__(self, url, budget):
                    urls.append(url)
                    split, filename = url.split('/')[-2:]
                    if split == 'test':
                        raise AssertionError('Test video requested')
                    payload = archives[split, filename[:-4]]
                    self.source = {'url': url, 'bytes': len(payload), 'etag': 'fixture'}
                    self.budget = budget
                    super().__init__(payload)
                def read(self, size=-1):
                    payload = super().read(size)
                    if payload:
                        self.budget.reserve(len(payload))
                    return payload
            def metadata_page(command, **kwargs):
                label = command[-1].split('/')[-2]
                return SimpleNamespace(stdout=pages[label])
            args = SimpleNamespace(output=root / 'expanded', reuse=parent, max_new_mib=1)
            with (patch.object(acquisition, 'LABELS', ('water', 'please')),
                  patch.object(acquisition, 'ResilientRanges', Reader),
                  patch.object(acquisition.shutil, 'disk_usage', return_value=SimpleNamespace(free=16 * 1024**3)),
                  patch.object(acquisition.subprocess, 'run', metadata_page), redirect_stdout(io.StringIO())):
                acquisition.acquire(args)
                self.assertEqual(len(checked_vocabulary_records(args.output)), 24)
                self.assertEqual(file_hash(parent / 'manifest.json'), original)
                self.assertFalse((args.output / 'videos/test').exists())
                self.assertEqual(len(urls), 4)
                acquisition.acquire(args)
                self.assertEqual(len(urls), 4)  # Complete resume uses no network.


if __name__ == '__main__':
    unittest.main()
