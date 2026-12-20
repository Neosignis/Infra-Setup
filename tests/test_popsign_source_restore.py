from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_popsign_vocabulary as fixtures

spec = importlib.util.spec_from_file_location('publisher_restore', Path(__file__).resolve().parents[1] / 'scripts/data/restore_popsign_vocabulary_sources.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class PublisherRestoreTests(unittest.TestCase):
    def fixture(self, base):
        root = base / 'vocabulary'
        root.mkdir()
        manifest = fixtures.VocabularyTests().fixture(root)
        contents = {}
        for r in manifest['records']:
            r['source_url'] = m.BASE + f"{r['publisher_split']}/{r['label']}.tar"
            r['archive_offset'] = 0
            contents[r['source_url']] = (root / r['path']).read_bytes()
        m.write_json(root / 'manifest.json', manifest)
        missing = manifest['records'][0]
        (root / missing['path']).unlink()
        return root, manifest, contents, missing

    def reader(self, contents, corrupt=False):
        class Reader(io.BytesIO):
            def __init__(self, url, budget):
                if '/test/' in url:raise AssertionError('Test source body must not be requested')
                super().__init__(contents[url] if not corrupt else b'wrong bytes')
                self.budget = budget
            def read(self, size=-1):
                result = super().read(size)
                if result:self.budget.reserve(len(result))
                return result
        return Reader

    def test_missing_source_recovery_preserves_manifest_and_test_reservation(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, contents, missing = self.fixture(Path(temp).resolve())
            before = m.file_hash(root / 'manifest.json')
            lock = m.file_hash(root / 'test-metadata-lock.json')
            with (patch.object(m, 'ResilientRanges', self.reader(contents)),
                  patch.object(m.shutil, 'disk_usage', return_value=SimpleNamespace(free=16 * 1024**3))):
                m.restore(root, 1)
            self.assertEqual(m.file_hash(root / missing['path']), missing['sha256'])
            self.assertEqual(m.file_hash(root / 'manifest.json'), before)
            self.assertEqual(m.file_hash(root / 'test-metadata-lock.json'), lock)
            self.assertFalse((root / 'videos/test').exists())

    def test_changed_publisher_bytes_never_replace_target(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, contents, missing = self.fixture(Path(temp).resolve())
            with (patch.object(m, 'ResilientRanges', self.reader(contents, corrupt=True)),
                  patch.object(m.shutil, 'disk_usage', return_value=SimpleNamespace(free=16 * 1024**3))):
                with self.assertRaisesRegex(ValueError, 'Publisher bytes differ'):
                    m.restore(root, 1)
            self.assertFalse((root / missing['path']).exists())
