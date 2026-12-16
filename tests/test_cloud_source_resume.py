from contextlib import redirect_stdout
import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('source_resume', Path(__file__).resolve().parents[1] / 'scripts/data/resume_sources_in_cloudshell.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class SourceResumeTests(unittest.TestCase):
    def fixture(self):
        chunks = [b'a' * (8 * 1024**2), b'XYZ']
        parts = [{'part_number': i, 'bytes': len(c), 'sha256': hashlib.sha256(c).hexdigest()}
                 for i, c in enumerate(chunks, 1)]
        full = hashlib.sha256(b''.join(chunks)).hexdigest()
        proof = {'full_sha256': full, 'bytes': sum(map(len, chunks)), 'part_size': 8 * 1024**2,
                 'parts': parts, 'composite_sha256': m.composite(parts)}
        data = json.dumps(proof)
        target = {'name': 'fixture', 'source_url': 'https://signdata.cc.gatech.edu/data/popsign_v1_0/game/val/hello.tar',
                  'sha256': full, 'bytes': proof['bytes'], 'key': 'fixture-key', 'upload_id': 'fixture-upload',
                  'proof_json': data, 'proof_sha256': hashlib.sha256(data.encode()).hexdigest()}
        head = {'ContentLength': target['bytes'], 'ServerSideEncryption': 'AES256', 'VersionId': 'v1',
                'Metadata': {'sha256': full}, 'ChecksumSHA256': proof['composite_sha256']}
        return chunks, proof, target, head

    def test_proof_and_publisher_host_are_pinned(self):
        chunks, proof, target, head = self.fixture()
        self.assertEqual(m.validate(target), proof)
        for mutation in ({'proof_sha256': '0' * 64}, {'sha256': '0' * 64},
                         {'source_url': 'https://untrusted.example/file'}):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                m.validate(target | mutation)

    def test_existing_object_is_verified_without_redownload(self):
        chunks, proof, target, head = self.fixture()
        with (patch.object(m, 'aws', return_value=head),
              patch.object(m, 'range_bytes', side_effect=AssertionError('Unnecessary source download')),
              redirect_stdout(io.StringIO())):
            m.finish({'bucket': 'bucket', 'account': 'account'}, target)

    def test_only_missing_source_part_is_fetched_and_completed(self):
        chunks, proof, target, head = self.fixture()
        remote = {1: {'PartNumber': 1, 'Size': len(chunks[0]), 'ETag': 'part1', 'ChecksumSHA256': m.checksum(chunks[0])}}
        done = False
        def aws(service, operation, *args, **kwargs):
            nonlocal done
            def arg(name): return args[args.index(name) + 1]
            if operation == 'head-object': return head if done else None
            if operation == 'list-parts': return {'Parts': list(remote.values())}
            if operation == 'upload-part':
                n = int(arg('--part-number'))
                self.assertEqual(n, 2)
                self.assertEqual(Path(arg('--body')).read_bytes(), chunks[1])
                remote[2] = {'PartNumber': 2, 'Size': len(chunks[1]), 'ETag': 'part2', 'ChecksumSHA256': m.checksum(chunks[1])}
                return remote[2]
            if operation == 'complete-multipart-upload':
                self.assertEqual(arg('--checksum-sha256'), proof['composite_sha256'])
                self.assertEqual([p['PartNumber'] for p in json.loads(arg('--multipart-upload'))['Parts']], [1, 2])
                done = True
                return {}
            raise AssertionError(operation)
        def source(url, start, size, total):
            self.assertEqual((start, size, total), (len(chunks[0]), len(chunks[1]), sum(map(len, chunks))))
            return chunks[1]
        with patch.object(m, 'aws', aws), patch.object(m, 'range_bytes', source), redirect_stdout(io.StringIO()):
            m.finish({'bucket': 'bucket', 'account': 'account'}, target)
        self.assertTrue(done)

    def test_changed_source_bytes_are_not_uploaded(self):
        chunks, proof, target, head = self.fixture()
        def aws(service, operation, *args, **kwargs):
            if operation == 'head-object':return None
            if operation == 'list-parts':return {'Parts': []}
            raise AssertionError('Incorrect source bytes must not reach S3')
        with patch.object(m, 'aws', aws), patch.object(m, 'range_bytes', return_value=b'wrong'), redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, 'source part differs'):
                m.finish({'bucket': 'bucket', 'account': 'account'}, target)

    def test_unverified_or_unversioned_final_object_is_rejected(self):
        chunks, proof, target, head = self.fixture()
        for mutation in ({'ContentLength': 1}, {'ChecksumSHA256': 'wrong'}, {'VersionId': 'null'}):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                m.verified(head | mutation, target, proof)


if __name__ == '__main__':
    unittest.main()
