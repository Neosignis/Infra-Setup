from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts/data'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('popsign_growth', SCRIPTS / 'grow_popsign_training.py')
growth = importlib.util.module_from_spec(spec)
spec.loader.exec_module(growth)
from neosignis.training.popsign_data import filename_identity, file_hash, fitting_records, reserved_record


class GrowthTests(unittest.TestCase):
    def fixture(self, root):
        parent = root / 'parent'; parent.mkdir(); (parent / 'provenance').mkdir()
        records, sources = [], {}
        for label in growth.SIGNS:
            mapping = {}
            contents = io.BytesIO()
            with tarfile.open(fileobj=contents, mode='w') as archive:
                for split, participant in [('train', '8000'), ('val', '8001'), ('test', '8002')]:
                    names = []
                    for repeat in range(2 if split == 'train' else 1):
                        name = f'4a.{participant}-{label}-2026_01_01_01_01_0{repeat}.000-0.mp4'
                        names.append(name)
                        payload = b'\0\0\0\x18ftypisom' + f'{split}-{label}-{repeat}'.encode()
                        if split == 'train':
                            member = tarfile.TarInfo(f'{label}/{name}'); member.size = len(payload)
                            archive.addfile(member, io.BytesIO(payload))
                        if repeat == 0:
                            path = f'videos/{split}/{label}/original.mp4'
                            record = {'id': f'popsign-v1-{split}-{label}-parent', 'path': path,
                                      'publisher_split': split, 'label': label, 'source_member': f'{label}/{name}',
                                      'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload),
                                      **filename_identity(name, label)}
                            records.append(record)
                            # Intentionally NO test file: no test content may be opened or copied.
                            if split != 'test':
                                target = parent / path; target.parent.mkdir(parents=True); target.write_bytes(payload)
                    mapping[split] = {'orig_name': {str(i): name for i, name in enumerate(names)}}
            sources[label] = contents.getvalue()
            (parent / 'provenance' / f'{label}.html').write_text("sourceMap=JSON.parse('" + json.dumps(mapping) + "')")
        lock = {'status': 'reserved_no_model_evaluation', 'reserved_records': [reserved_record(r) for r in records if r['publisher_split'] == 'test']}
        (parent / 'test-lock.json').write_text(json.dumps(lock))
        manifest = {'schema_version': growth.SCHEMA, 'dataset': 'popsign_v1_0', 'category': 'game',
                    'published_license': 'CC BY 4.0', 'status': 'selected_original_videos_downloaded',
                    'records': records, 'test_lock_sha256': file_hash(parent / 'test-lock.json')}
        (parent / 'manifest.json').write_text(json.dumps(manifest))
        args = SimpleNamespace(parent=parent, parent_sha256=file_hash(parent / 'manifest.json'), output=root / 'expanded',
                               train_per_participant=2, max_new_mib=1, max_transfer_mib=3, resume=False)
        return args, manifest, sources

    def reader(self, sources):
        class Reader(io.BytesIO):
            def __init__(self, url, budget):
                if '/train/' not in url:
                    raise AssertionError('Only training archives may be requested')
                label = url.rsplit('/', 1)[1][:-4]
                super().__init__(sources[label]); self.url, self.budget = url, budget
                self.source = {'url': url, 'bytes': len(sources[label]), 'etag': 'fixture'}
            def read(self, size=-1):
                result = super().read(size)
                if result:
                    self.budget.reserve(len(result)); self.budget.received += len(result)
                return result
        return Reader

    def test_growth_preserves_both_evaluation_sets_without_test_files(self):
        with tempfile.TemporaryDirectory() as directory:
            args, parent, sources = self.fixture(Path(directory))
            with (patch.object(growth, 'ResilientRanges', self.reader(sources)),
                  patch.object(growth.shutil, 'disk_usage', return_value=SimpleNamespace(free=16 * 1024**3)),
                  redirect_stdout(io.StringIO())):
                growth.grow(args)
            manifest = json.loads((args.output / 'manifest.json').read_text())
            self.assertEqual(manifest['status'], 'selected_original_videos_downloaded')
            self.assertEqual(len([r for r in manifest['records'] if r['publisher_split'] == 'train']), 6)
            self.assertEqual([r for r in manifest['records'] if r['publisher_split'] != 'train'],
                             [r for r in parent['records'] if r['publisher_split'] != 'train'])
            self.assertEqual(file_hash(args.output / 'test-lock.json'), parent['test_lock_sha256'])
            self.assertFalse((args.output / 'videos/test').exists())
            self.assertEqual(len(fitting_records(args.output, manifest)), 9)
            self.assertEqual(file_hash(args.parent / 'manifest.json'), args.parent_sha256)
            args.resume = True
            with patch.object(growth, 'ResilientRanges', side_effect=AssertionError('No repeated network acquisition')), redirect_stdout(io.StringIO()):
                growth.grow(args)
            new_record = next(r for r in manifest['records'] if r.get('reused_from', 'parent') is None)
            (args.output / new_record['path']).write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'video changed'):
                growth.grow(args)

    def test_selection_avoids_existing_recording_group_and_is_order_independent(self):
        with tempfile.TemporaryDirectory() as directory:
            args, manifest, sources = self.fixture(Path(directory))
            indexes = {}
            for label in growth.SIGNS:
                reader = self.reader(sources)(growth.BASE + f'train/{label}.tar', growth.Budget(1024**2))
                metadata = growth.metadata_map((args.parent / 'provenance' / f'{label}.html').read_text(), label)['train']
                indexes[label] = growth.index_archive(reader, metadata, Path(directory) / f'{label}.json')
            first = growth.selected_additions(manifest['records'], indexes, 2)
            second = growth.selected_additions(manifest['records'], {label: list(reversed(rows)) for label, rows in indexes.items()}, 2)
            self.assertEqual(first, second)
            for label in growth.SIGNS:
                indexes[label].append(indexes[label][-1] | {'bytes': growth.MAX_CLIP + 1,
                    'source_member': f'{label}/oversized.mp4', 'recording_group': 'different-but-oversized'})
            with self.assertRaisesRegex(ValueError, 'Insufficient'):
                growth.selected_additions(manifest['records'], indexes, 3)

    def test_resume_cannot_reset_failed_transfer_reservations(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'budget.json'
            budget = growth.PersistentBudget(100, path, {})
            budget.reserve(80)
            resumed = growth.PersistentBudget(100, path, {})
            self.assertEqual(resumed.reserved, 80)
            with self.assertRaisesRegex(ValueError, 'budget'):
                resumed.reserve(21)

    def test_changed_parent_is_rejected_before_network_or_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            args, _, _ = self.fixture(Path(directory))
            args.parent_sha256 = 'changed'
            with patch.object(growth, 'ResilientRanges', side_effect=AssertionError('Network not allowed')):
                with self.assertRaisesRegex(ValueError, 'identity changed'):
                    growth.grow(args)
            self.assertFalse(args.output.exists())

    def test_retry_discards_stale_cached_header_and_rewinds(self):
        reader = growth.ResilientRanges.__new__(growth.ResilientRanges)
        reader.position, reader.cache_start, reader.cache = 100, 0, b'stale'
        calls = []
        def read(instance, size):
            calls.append(size)
            if len(calls) == 1:
                instance.cache_start = 100
                raise growth.subprocess.CalledProcessError(28, 'curl')
            self.assertEqual((instance.position, instance.cache_start, instance.cache), (100, 100, b''))
            return b'correct-header'
        with patch.object(growth.HeaderCachedRanges, 'read', read), patch.object(growth.time, 'sleep'):
            self.assertEqual(reader.read(512), b'correct-header')
        self.assertEqual(len(calls), 2)


if __name__ == '__main__':
    unittest.main()
