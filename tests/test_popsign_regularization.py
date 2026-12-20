import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
import av
import numpy as np
import torch
from neosignis.training.popsign_model import decode_rgb,PopSignBackend,make_model
from neosignis.training.regularized_vocabulary import FAMILY,decode_samples,features,load_checkpoint,make_regularized_model


class RegularizationTests(unittest.TestCase):
    def test_dense_sampler_preserves_exact_old_sixteen_frame_inputs_and_full_span(self):
        payload=io.BytesIO()
        with av.open(payload,'w',format='mp4') as video:
            stream=video.add_stream('mpeg4',rate=24);stream.width=32;stream.height=48;stream.pix_fmt='yuv420p'
            for i in range(40):
                for packet in stream.encode(av.VideoFrame.from_ndarray(np.full((48,32,3),i*5,np.uint8),format='rgb24')):video.mux(packet)
            for packet in stream.encode():video.mux(packet)
        samples,detail=decode_samples(payload.getvalue())
        old,_=decode_rgb(payload.getvalue(),side=128)
        self.assertTrue(np.array_equal(samples[16],old))
        for count in [16,32]:
            self.assertEqual(samples[count].shape,(count,128,128,3))
            self.assertEqual(detail['sampled_frame_indices'][str(count)][0],0)
            self.assertEqual(detail['sampled_frame_indices'][str(count)][-1],39)
            self.assertTrue(np.all(samples[count][:,:,:15]==127))
        with self.assertRaises(ValueError):decode_samples(b'',counts=(32,))

    def test_motion_features_work_for_both_counts_without_input_mutation(self):
        for count in [16,32]:
            values=np.stack([np.full((128,128,3),i*4,np.uint8) for i in range(count)])[None]
            original=values.copy();x=features(values,[0])
            self.assertEqual(x.shape,(1,count,3,128,128))
            self.assertTrue(torch.equal(x[:,0],torch.zeros_like(x[:,0])))
            self.assertGreater(float(x[:,1:].min()),0)
            self.assertTrue(np.array_equal(values,original))

    def test_dropout_checkpoint_roundtrip_remains_unavailable_to_call_backend(self):
        torch.set_num_threads(2)
        torch.manual_seed(19);original=make_model(label_count=2).eval()
        torch.manual_seed(19);control=make_regularized_model(['a','b'],0.).eval()
        sample=torch.zeros(1,16,3,128,128)
        with torch.inference_mode():torch.testing.assert_close(control(sample),original(sample),rtol=0,atol=0)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);model=make_regularized_model(['a','b'],.2).eval()
            torch.save(model.state_dict(),root/'model.pt')
            config={'model_family':FAMILY,'frames':32,'side':128,'representation':'temporal_difference',
                'labels':['a','b'],'dropout':.2,'initialization':'random_no_pretrained_weights',
                'pretrained_dependencies':[],'training_dataset':'popsign_v1_0','quality_validated':False,
                'production_promotion':False,'checkpoint_sha256':hashlib.sha256((root/'model.pt').read_bytes()).hexdigest()}
            (root/'model.json').write_text(json.dumps(config));restored,_=load_checkpoint(root)
            x=torch.randn(1,32,3,128,128)
            with torch.inference_mode():torch.testing.assert_close(restored(x),model(x))
            self.assertFalse(PopSignBackend(root).available())
            (root/'model.pt').write_bytes(b'changed')
            with self.assertRaises(ValueError):load_checkpoint(root)

    def test_interrupted_cache_rejects_changed_completed_frames(self):
        from unittest.mock import patch
        path=Path(__file__).resolve().parents[1]/'scripts/data/run_popsign_regularization.py'
        spec=importlib.util.spec_from_file_location('cache_runner',path)
        runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);out=root/'output';out.mkdir();(root/'manifest.json').write_text('{"fixture":true}')
            records=[]
            for i in range(2):
                (root/f'{i}.mp4').write_bytes(str(i).encode())
                records.append({'id':str(i),'path':f'{i}.mp4','sha256':hashlib.sha256(str(i).encode()).hexdigest()})
            frames={c:np.zeros((c,128,128,3),np.uint8) for c in [16,32]}
            with patch.object(runner,'decode_samples',side_effect=[(frames,{}),ValueError('interrupted')]):
                with self.assertRaisesRegex(ValueError,'interrupted'):runner.caches(root,out,records)
            values=np.load(out/'frames16.npy',mmap_mode='r+',allow_pickle=False);values[0,0,0,0,0]=255;values.flush()
            with self.assertRaisesRegex(ValueError,'cached frames changed'):runner.caches(root,out,records)

    def test_short_regularized_fit_restores_selected_checkpoint_without_test_inputs(self):
        path=Path(__file__).resolve().parents[1]/'scripts/data/run_popsign_regularization.py'
        spec=importlib.util.spec_from_file_location('regularization_runner',path)
        runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
        previous=torch.are_deterministic_algorithms_enabled()
        try:
            with tempfile.TemporaryDirectory() as tmp,redirect_stdout(io.StringIO()):
                root=Path(tmp);(root/'manifest.json').write_text('{"fixture":true}')
                labels=['a','b'];records=[{'id':str(i),'label':labels[i%2],'publisher_split':'train' if i<4 else 'val'} for i in range(6)]
                images=np.random.default_rng(7).integers(0,256,size=(6,16,128,128,3),dtype=np.uint8)
                cfg={'id':'fixture','frames':16,'dropout':.2,'weight_decay':.01,'early_stopping':True}
                r=runner.train(images,records,labels,root,root/'run',cfg,max_epochs=2)
                self.assertEqual(r['test_examples_used'],0);self.assertTrue(r['checkpoint_roundtrip_passed'])
                self.assertEqual(r['training_ids'],['0','1','2','3']);self.assertEqual(r['validation_ids'],['4','5'])
                self.assertGreater(r['changed_parameter_tensors'],0)
                self.assertIn(r['model']['selected_epoch'],[1,2])
                self.assertTrue(r['validation_used_for_epoch_selection'])
                self.assertFalse(r['production_promotion'])
        finally:torch.use_deterministic_algorithms(previous)
