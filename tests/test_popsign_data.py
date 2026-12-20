import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from neosignis.training.popsign_data import (
    SIGNS, file_hash, filename_identity, fitting_records, metadata_map, reserved_record, validate_partitions,
)
from neosignis.training.popsign_model import checked_records


class PopSignPartitionTests(unittest.TestCase):
    def records(self):
        records = []
        for split, signer in [('train', '4a.8006'), ('val', '4a.8005'), ('test', '4a.8031')]:
            for label in SIGNS:
                name = f'{label}/{signer}-{label}-2023_01_02_10_00_00.123-0.mp4'
                data = f'{split}-{label}'.encode()
                records.append({'id': f'popsign-v1-{split}-{label}', 'publisher_split': split,
                                'label': label, 'source_member': name,
                                **filename_identity(name, label), 'bytes': len(data),
                                'sha256': hashlib.sha256(data).hexdigest(), 'path': f'{split}-{label}.mp4'})
        return records

    def test_filename_prefix_aliases_and_labels(self):
        a = filename_identity('hello/4a.8041-hello-2023_01_02_10_00_00.123-0.mp4', 'hello')
        b = filename_identity('gtsignstudy4a.8041-hello-2023_01_02_10_00_00.123-0.mp4', 'hello')
        self.assertEqual(a, b)
        for name in ['../hello.mp4', 'hello/unknown.mp4', 'yes/4a.8041-hello-2023_01_02_10_00_00.123-0.mp4',
                     '4a.8041-yes-2023_01_02_10_00_00.123-0.mp4']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                filename_identity(name, 'hello')

    def test_metadata_never_evaluates_javascript_and_rejects_split_overlap(self):
        records = self.records()
        data = {split: {'orig_name': {str(i): r['source_member'].split('/')[-1]
                                     for i, r in enumerate(records) if r['publisher_split'] == split and r['label'] == 'hello'}}
                for split in ('train', 'val', 'test')}
        html = 'const sourceMap=JSON.parse(\'' + json.dumps(data) + '\'); throw new Error("do not run")'
        self.assertEqual(len(metadata_map(html, 'hello')['train']), 1)
        data['test'] = data['train']
        with self.assertRaisesRegex(ValueError, 'overlap'):
            metadata_map('sourceMap=JSON.parse(\'' + json.dumps(data) + '\')', 'hello')

    def test_duplicate_content_in_any_partition_is_rejected(self):
        records = self.records()
        records[1]['sha256'] = records[0]['sha256']
        with self.assertRaisesRegex(ValueError, 'Duplicate content'):
            validate_partitions(records)
        records = self.records()
        records[-1]['sha256'] = records[0]['sha256']
        with self.assertRaisesRegex(ValueError, 'overlap'):
            validate_partitions(records)

    def test_signer_overlap_and_identity_tampering_are_rejected(self):
        records = self.records()
        records[-1]['source_member'] = records[-1]['source_member'].replace('8031', '8006')
        records[-1]['signer_id'] = '4a.8006'
        records[-1]['recording_group'] = records[-1]['recording_group'].replace('8031', '8006')
        with self.assertRaisesRegex(ValueError, 'overlap'):
            validate_partitions(records)
        records = self.records()
        records[0]['signer_id'] = 'changed'
        with self.assertRaisesRegex(ValueError, 'identity changed'):
            validate_partitions(records)

    def test_fitting_reads_no_test_video_and_changed_reservation_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            records = self.records()
            # Test files intentionally do not exist: fitting must never open them.
            for record in records:
                if record['publisher_split'] != 'test':
                    (root / record['path']).write_bytes(f'{record["publisher_split"]}-{record["label"]}'.encode())
            lock = {'status': 'reserved_no_model_evaluation',
                    'reserved_records': [reserved_record(r) for r in records if r['publisher_split'] == 'test']}
            (root / 'test-lock.json').write_text(json.dumps(lock))
            manifest = {'schema_version': 'neosignis.popsign-expanded.v1', 'dataset': 'popsign_v1_0',
                        'category': 'game', 'published_license': 'CC BY 4.0',
                        'status': 'selected_original_videos_downloaded', 'records': records,
                        'test_lock_sha256': file_hash(root / 'test-lock.json')}
            (root / 'manifest.json').write_text(json.dumps(manifest))
            self.assertEqual(len(checked_records(root)), 6)
            self.assertEqual({r['publisher_split'] for r in fitting_records(root, manifest)}, {'train', 'val'})
            (root / 'test-lock.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'lock changed'):
                checked_records(root)


if __name__ == '__main__':
    unittest.main()
