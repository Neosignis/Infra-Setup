from contextlib import redirect_stdout
import base64
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('migration', Path(__file__).resolve().parents[1] / 'scripts/data/migrate_datasets_s3.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.corrupt_key = None

    def head(self, key):
        if key not in self.objects:
            return None
        data = self.objects[key]
        digest = hashlib.sha256(data).hexdigest()
        return {'ContentLength': len(data), 'ChecksumSHA256': base64.b64encode(bytes.fromhex(digest)).decode(),
                'ServerSideEncryption': 'AES256', 'Metadata': {'sha256': digest}, 'VersionId': 'test-version',
                'ETag': 'not-used-for-integrity'} | ({'ChecksumSHA256': 'wrong'} if key == self.corrupt_key else {})

    def put(self, path, key, digest):
        data = Path(path).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('BadDigest')
        if key in self.objects:
            raise AssertionError('Should not overwrite immutable objects')
        self.objects[key] = data

    def get(self, key, path, version=None):
        assert version == 'test-version'
        Path(path).write_bytes(self.objects[key])

    def versions(self):
        return [{'Key': key, 'VersionId': 'test-version', 'Size': len(data)} for key, data in self.objects.items()]


class MigrationTests(unittest.TestCase):
    def fixture(self, directory):
        directory = directory.resolve()  # macOS /var aliases /private/var.
        root = directory / 'source'
        root.mkdir()
        media = root / 'train.mp4'
        media.write_bytes(b'original isolated-sign recording')
        os.link(media, root / 'alias.mp4')
        (root / 'test-lock.json').write_text('{"frozen":true}')
        plan = m.make_plan([{'id': 'pilot', 'root': str(root), 'restore_path': 'data/local/pilot',
                             'group': 'popsign-v1', 'namespace': 'project'}])
        manifest = directory / 'snapshot/manifest.json'
        m.atomic_json(manifest, plan)
        return root, manifest, plan

    def test_deduplicated_verified_offload_retains_metadata_and_restores(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, plan = self.fixture(Path(temp))
            self.assertEqual(len(plan['records']), 3)
            self.assertEqual(len(plan['objects']), 2)
            s3 = FakeS3()
            state = m.offload(manifest, cleanup=True, s3=s3)
            self.assertEqual(state['status'], 'complete_verified_and_offloaded')
            self.assertEqual(len(state['removed_local_files']), 2)
            self.assertTrue((root / 'test-lock.json').exists())
            self.assertFalse((root / 'train.mp4').exists())
            self.assertIn(state['cloud_manifest_key'], s3.objects)
            out = Path(temp) / 'restore'
            self.assertEqual(m.restore(manifest, 'pilot', out, s3), 3)
            self.assertEqual((out / 'data/local/pilot/train.mp4').read_bytes(), b'original isolated-sign recording')
            self.assertEqual((out / 'data/local/pilot/test-lock.json').read_bytes(), (root / 'test-lock.json').read_bytes())
            # Resume validates existing objects, never repeats writes.
            original = dict(s3.objects)
            m.offload(manifest, cleanup=True, s3=s3)
            self.assertEqual(s3.objects, original)

    def test_bad_cloud_checksum_cannot_trigger_removal(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, plan = self.fixture(Path(temp))
            obj = next(o for o in plan['objects'] if o['bytes'] == len(b'original isolated-sign recording'))
            s3 = FakeS3()
            s3.objects[obj['key']] = (root / 'train.mp4').read_bytes()
            s3.corrupt_key = obj['key']
            with self.assertRaisesRegex(ValueError, 'verification failed'):
                m.offload(manifest, cleanup=True, s3=s3)
            self.assertTrue((root / 'train.mp4').exists())
            self.assertTrue((root / 'alias.mp4').exists())

    def test_local_changes_after_inventory_are_not_removed(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, plan = self.fixture(Path(temp))
            (root / 'train.mp4').write_bytes(b'changed recording')
            with self.assertRaisesRegex(ValueError, 'unchanged local source'):
                m.offload(manifest, cleanup=True, s3=FakeS3())
            self.assertEqual((root / 'train.mp4').read_bytes(), b'changed recording')

    def test_interruption_after_unlink_is_resumable_from_cloud_manifest(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, plan = self.fixture(Path(temp))
            s3 = FakeS3()
            original = m.prune_verified
            def interrupted(records):
                result = original(records)
                if result:
                    raise RuntimeError('simulated interruption after unlink')
                return result
            with patch.object(m, 'prune_verified', interrupted):
                with self.assertRaisesRegex(RuntimeError, 'simulated interruption'):
                    m.offload(manifest, workers=1, cleanup=True, s3=s3)
            state = m.offload(manifest, cleanup=True, s3=s3)
            self.assertEqual(state['status'], 'complete_verified_and_offloaded')
            self.assertTrue(state['cloud_manifest_key'] in s3.objects)

    def test_symlinks_are_excluded_and_restore_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, plan = self.fixture(Path(temp))
            outside = Path(temp) / 'outside.mp4'
            outside.write_bytes(b'not in dataset')
            (root / 'unsafe.mp4').symlink_to(outside)
            new = m.make_plan(plan['scopes'])
            self.assertFalse(any(r['path'].endswith('unsafe.mp4') for r in new['records']))
            s3 = FakeS3()
            m.offload(manifest, s3=s3)
            out = Path(temp) / 'restore/data/local/pilot'
            out.mkdir(parents=True)
            (out / 'alias.mp4').write_bytes(b'keep this changed file')
            with self.assertRaisesRegex(ValueError, 'overwrite'):
                m.restore(manifest, 'pilot', Path(temp) / 'restore', s3)
            self.assertEqual((out / 'alias.mp4').read_bytes(), b'keep this changed file')

    def test_unversioned_or_unencrypted_cloud_copy_is_not_accepted(self):
        s3 = FakeS3()
        data = b'data'
        s3.objects['key'] = data
        obj = {'key': 'key', 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        for changes in ({'VersionId': 'null'}, {'ServerSideEncryption': 'aws:kms'}, {'ContentLength': 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                m.verify_head(s3.head('key') | changes, obj)

    def test_missing_source_does_not_block_others_or_claim_complete(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, plan = self.fixture(Path(temp))
            (root / 'train.mp4').unlink()
            (root / 'alias.mp4').unlink()
            s3 = FakeS3()
            result = m.offload(manifest, cleanup=True, s3=s3, allow_missing=True)
            self.assertEqual(result['status'], 'incomplete_sources_unavailable')
            self.assertEqual(len(result['missing_objects']), 1)
            self.assertEqual(len(result['verified_objects']), 1)
            self.assertTrue((root / 'test-lock.json').exists())
            missing = next(o for o in plan['objects'] if o['key'] in result['missing_objects'])
            excluded = manifest.with_name('exclusions.json')
            m.atomic_json(excluded, {'schema_version': 'neosignis.cloud-migration-exclusions.v1',
                                     'authorization': 'User explicitly deleted this source',
                                     'excluded_objects': [missing]})
            final = m.finalize_exclusions(manifest, excluded, s3)
            self.assertEqual(final['status'], 'complete_verified_offloaded_with_authorized_exclusions')
            self.assertIn(final['completion_key'], s3.objects)

    def test_finalization_checks_remaining_cloud_versions(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, plan = self.fixture(Path(temp))
            s3 = FakeS3()
            m.offload(manifest, cleanup=True, s3=s3)
            obj = plan['objects'][0]
            del s3.objects[obj['key']]
            excluded = manifest.with_name('exclusions.json')
            m.atomic_json(excluded, {'schema_version': 'neosignis.cloud-migration-exclusions.v1',
                                     'authorization': 'No objects excluded', 'excluded_objects': []})
            with self.assertRaisesRegex(ValueError, 'version is no longer present'):
                m.finalize_exclusions(manifest, excluded, s3)

    def test_multipart_resumes_parts_and_verifies_composite_sha256(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, plan = self.fixture(Path(temp))
            obj = next(o for o in plan['objects'] if o['bytes'] == len(b'original isolated-sign recording'))
            records = [r for r in plan['records'] if r['key'] == obj['key']]
            class Multipart(m.S3):
                def __init__(self):
                    super().__init__(plan, manifest.parent)
                    self.fake = FakeS3()
                    self.parts, self.history = {}, []
                    self.failed = False
                    self.metadata = {}
                    self.composite = None
                def head(self, key):
                    head = self.fake.head(key)
                    if head and key == obj['key']:
                        head.update(ChecksumSHA256=self.composite, Metadata=self.metadata)
                    return head
                def put(self, path, key, digest):
                    if key == obj['key']:
                        return self.multipart(path, key, digest)
                    return self.fake.put(path, key, digest)
                def call(self, service, operation, *args, **kwargs):
                    def arg(name):return args[args.index(name) + 1]
                    if operation == 'create-multipart-upload':
                        self.metadata = json.loads(arg('--metadata'))
                        return {'UploadId': 'fixture-upload'}
                    if operation == 'list-parts':
                        return {'Parts': [dict(v, PartNumber=n) for n, v in self.parts.items()]}
                    if operation == 'upload-part':
                        n = int(arg('--part-number'))
                        self.history.append(n)
                        if n == 2 and not self.failed:
                            self.failed = True
                            raise RuntimeError('simulated dropped connection')
                        data = Path(arg('--body')).read_bytes()
                        checksum = base64.b64encode(hashlib.sha256(data).digest()).decode()
                        assert checksum == arg('--checksum-sha256')
                        self.parts[n] = {'Size': len(data), 'ETag': str(n), 'ChecksumSHA256': checksum, 'data': data}
                        return self.parts[n]
                    if operation == 'complete-multipart-upload':
                        self.fake.objects[obj['key']] = b''.join(self.parts[n]['data'] for n in sorted(self.parts))
                        self.composite = arg('--checksum-sha256')
                        return {}
                    raise AssertionError(operation)
            s3 = Multipart()
            original = m.multipart_proof
            with patch.object(m, 'multipart_proof', lambda p, h: original(p, h, part_size=8)):
                with self.assertRaisesRegex(RuntimeError, 'dropped connection'):
                    m.ensure_object(s3, obj, records)
                self.assertTrue((root / 'train.mp4').exists())
                receipt = m.ensure_object(s3, obj, records)
            self.assertEqual(s3.history.count(1), 1)
            self.assertEqual(receipt['sha256'], obj['sha256'])
            self.assertEqual(receipt['checksum_sha256'], s3.composite)
            self.assertIsNotNone(receipt['proof_key'])
            self.assertEqual(s3.fake.objects[obj['key']], (root / 'train.mp4').read_bytes())

    def test_parallel_restore_recovers_failed_partial_and_reuses_duplicate(self):
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root, manifest, plan = self.fixture(Path(temp))
            s3 = FakeS3()
            m.offload(manifest, cleanup=True, s3=s3)
            out = Path(temp).resolve() / 'restore'
            folder = out / 'data/local/pilot'
            folder.mkdir(parents=True)
            partial = folder / 'alias.mp4.s3-restore-partial'
            partial.write_bytes(b'truncated download')
            self.assertEqual(m.restore(manifest, 'pilot', out, s3, workers=3), 3)
            self.assertFalse(partial.exists())
            self.assertEqual((folder / 'alias.mp4').read_bytes(), b'original isolated-sign recording')
            self.assertEqual((folder / 'alias.mp4').stat().st_ino, (folder / 'train.mp4').stat().st_ino)


if __name__ == '__main__':
    unittest.main()
