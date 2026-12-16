import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout


spec = importlib.util.spec_from_file_location(
    'popsign_subset', Path(__file__).resolve().parents[1] / 'scripts/data/download_popsign_subset.py')
subset = importlib.util.module_from_spec(spec)
spec.loader.exec_module(subset)


class PopSignSubsetTests(unittest.TestCase):
    def test_transfer_budget_refuses_more_bytes_before_request(self):
        budget = subset.Budget(512)
        budget.reserve(512)
        with self.assertRaisesRegex(ValueError, 'budget'):
            budget.reserve(1)
        self.assertEqual(budget.reserved, 512)

    def test_exact_range_and_entity_are_required(self):
        source = {'bytes': 1000, 'etag': '"source"'}
        valid = {'status': 206, 'content-range': 'bytes 0-511/1000', 'etag': '"source"'}
        subset.check_range(valid, 0, 511, source)
        for replacement in ({'status': 200}, {'etag': '"changed"'},
                            {'content-range': 'bytes 1-512/1000'}, {'content-encoding': 'gzip'}):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                subset.check_range(valid | replacement, 0, 511, source)

    def test_redirect_headers_use_final_response(self):
        result = subset.parse_headers('HTTP/1.1 302 Found\nContent-Length: 0\n\n'
                                      'HTTP/2 206\nContent-Length: 512\nETag: "final"\n')
        self.assertEqual(result['status'], 206)
        self.assertEqual(result['content-length'], '512')

    def test_paths_must_stay_under_the_publisher_sign(self):
        for name in ('../clip.mp4', '/hello/clip.mp4', 'hello/../clip.mp4',
                     'other/clip.mp4', 'hello\\clip.mp4', 'hello/C:clip.mp4'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                subset.member_name(tarfile.TarInfo(name), 'hello')

    def test_links_are_not_extracted(self):
        member = tarfile.TarInfo('hello/link.mp4')
        member.type = tarfile.SYMTYPE
        with self.assertRaisesRegex(ValueError, 'Links'):
            subset.member_name(member, 'hello')

    def test_acquisition_preserves_bytes_and_validation_partition(self):
        payload = b'\x00\x00\x00\x18ftypisom' + b'original-video-bytes'
        archive_bytes = io.BytesIO()
        with tarfile.open(fileobj=archive_bytes, mode='w') as archive:
            member = tarfile.TarInfo('hello/publisher-id.mp4')
            member.size = len(payload)
            archive.addfile(member, io.BytesIO(payload))
        reader = io.BytesIO(archive_bytes.getvalue())
        reader.source = {'url': subset.BASE + 'val/hello.tar'}
        reader.budget = subset.Budget(1024)
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            records = []
            root = Path(directory)
            subset.acquire_members(reader, root, 'hello', 'val', 1, records)
            self.assertEqual(records[0]['publisher_split'], 'val')
            self.assertEqual(records[0]['source_member'], 'hello/publisher-id.mp4')
            self.assertEqual((root / records[0]['path']).read_bytes(), payload)
            self.assertIsNone(records[0]['signer_id'])
            self.assertEqual(records[0]['sha256'], hashlib.sha256(payload).hexdigest())
            (root / 'manifest.json').write_text(json.dumps({'records': records}))
            self.assertEqual(subset.verify(root)['clips'], 1)
            (root / records[0]['path']).write_bytes(payload[:-1] + b'!')
            with self.assertRaisesRegex(ValueError, 'integrity'):
                subset.verify(root)

    def test_network_reader_rejects_nonpublisher_urls_before_network(self):
        with self.assertRaisesRegex(ValueError, 'official PopSign'):
            subset.ArchiveRanges('https://example.com/data.tar', subset.Budget(1024))


if __name__ == '__main__':
    unittest.main()
