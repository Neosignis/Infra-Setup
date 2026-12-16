import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/data'))
import expand_popsign_vocabulary as expansion
from neosignis.training.popsign_data import filename_identity
import test_popsign_vocabulary as fixture_module


class VocabularyExpansionTests(unittest.TestCase):
    def test_keeps_parent_participants_and_respects_smallest_label_coverage(self):
        records=[{'label':'why','publisher_split':'train','signer_id':'a'},
                 {'label':'why','publisher_split':'val','signer_id':'test-person'}]
        metadata={x:{'signer_id':x} for x in ['a','b','c']}
        result=expansion.missing_participants(records,metadata,'why',3)
        self.assertEqual(set(result),{'b','c'})
        self.assertEqual(result,expansion.missing_participants(records,metadata,'why',3))
        with self.assertRaises(ValueError):expansion.missing_participants(records,metadata,'why',4)

    def test_training_tar_selection_skips_same_participant_and_never_needs_test(self):
        payload=io.BytesIO(); metadata={}
        with tarfile.open(fileobj=payload,mode='w') as archive:
            for person,segment in [('4a.8001',0),('4a.8001',1),('4a.8002',0)]:
                name=f'why/{person}-why-2023_01_02_10_00_00.123-{segment}.mp4'
                data=b'original-recording';info=tarfile.TarInfo(name);info.size=len(data)
                archive.addfile(info,io.BytesIO(data));metadata[Path(name).name]=filename_identity(name,'why')
        result=expansion.select_missing(io.BytesIO(payload.getvalue()),'why',metadata,{'4a.8002'})
        self.assertEqual(len(result),1);self.assertEqual(result[0]['signer_id'],'4a.8002')
        self.assertEqual(result[0]['source_url'],expansion.BASE+'train/why.tar')
        with self.assertRaises(ValueError):expansion.select_missing(io.BytesIO(payload.getvalue()),'why',{}, {'4a.8002'})

    def test_new_version_preserves_parent_validation_lock_and_reuses_exact_cloud_version(self):
        with tempfile.TemporaryDirectory() as temp:
            parent=Path(temp)/'parent';parent.mkdir();fixture_module.VocabularyTests().fixture(parent)
            original=json.loads((parent/'manifest.json').read_text())
            root=Path(temp)/'expanded';root.mkdir()
            additions=[];payload=b'\x00\x00\x00\x18ftypnew-original'
            for label in original['labels']:
                name=f'{label}/4a.8004-{label}-2023_01_02_10_00_00.123-0.mp4'
                raw=payload+label.encode();identity=filename_identity(name,label)
                token=hashlib.sha256(name.encode()).hexdigest()[:24]
                additions.append({'id':token,'path':f'videos/train/{label}/{token}.mp4','label':label,
                    'publisher_split':'train','source_member':name,**identity,'bytes':len(raw),
                    'sha256':hashlib.sha256(raw).hexdigest(),'cloud_object':{'key':label,'version_id':'version-1'},
                    'source_url':expansion.BASE+f'train/{label}.tar'})
            selection={'parent':str(parent),'parent_manifest_sha256':expansion.file_hash(parent/'manifest.json'),
                'target_per_word':2,'frozen_test_metadata_sha256':expansion.file_hash(parent/'test-metadata-lock.json'),
                'labels':original['labels'],'additional_records':additions,'transfer_cap_bytes':1024,
                'parent_validation_ids':[r['id'] for r in original['records'] if r['publisher_split']=='val']}
            (root/'expansion-plan.json').write_text(json.dumps(selection))
            calls=[];bad=True
            class Cloud:
                def __init__(self,*a):pass
                def get(self,key,path,version):
                    calls.append((key,version));path.write_bytes(b'changed' if bad else payload+key.encode())
            before=expansion.file_hash(parent/'manifest.json')
            with patch.object(expansion,'S3',Cloud),patch.object(expansion,'checked_vocabulary_records',return_value=original['records']):
                with self.assertRaisesRegex(ValueError,'differs'):
                    expansion.acquire(SimpleNamespace(output=root,source_only=False))
                self.assertTrue(all(not (root/r['path']).exists() for r in additions))
                bad=False;calls.clear()
                expansion.acquire(SimpleNamespace(output=root,source_only=False))
            final=json.loads((root/'manifest.json').read_text())
            self.assertEqual(len(final['records']),6)
            self.assertNotIn('error',final)
            self.assertEqual(set(calls),{(x,'version-1') for x in original['labels']})
            self.assertEqual(expansion.file_hash(parent/'manifest.json'),before)
            self.assertEqual(expansion.file_hash(parent/'test-metadata-lock.json'),expansion.file_hash(root/'test-metadata-lock.json'))
            for r in original['records']:
                self.assertEqual((parent/r['path']).stat().st_ino,(root/r['path']).stat().st_ino)
            self.assertEqual([r['id'] for r in final['records'] if r['publisher_split']=='val'],selection['parent_validation_ids'])
