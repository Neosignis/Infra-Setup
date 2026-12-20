"""One expanded-data control plus two preregistered regularization/temporal experiments."""
import argparse
import copy
import hashlib
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import resource
import shutil
import sys
import time
import numpy as np
import torch
import av
from neosignis.training.popsign_data import file_hash
from neosignis.training.popsign_vocabulary import checked_vocabulary_records
from neosignis.training.regularized_vocabulary import FAMILY,decode_samples,evaluate,features,make_regularized_model,load_checkpoint
from neosignis.training.classification_metrics import classification_metrics

SEED=20261123
CONFIGS=[{'id':'expanded-motion16','frames':16,'dropout':0.,'weight_decay':.001,'early_stopping':False},
         {'id':'regularized-motion16','frames':16,'dropout':.2,'weight_decay':.01,'early_stopping':True},
         {'id':'regularized-motion32','frames':32,'dropout':.2,'weight_decay':.01,'early_stopping':True}]


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_name(path.name+'.partial')
    temp.write_text(json.dumps(value,indent=2)+'\n');temp.replace(path)


def caches(root,out,records):
    contract={'dataset_sha256':file_hash(root/'manifest.json'),'ids':[r['id'] for r in records],
        'side':128,'frames':[16,32],'source_code_sha256':file_hash(Path('src/neosignis/training/regularized_vocabulary.py'))}
    index=out/'cache.json'
    if index.exists():
        saved=json.loads(index.read_text())
        if saved['contract']!=contract:raise ValueError('Cache contract differs')
        for c,digest in saved['sha256'].items():
            if file_hash(out/f'frames{c}.npy')!=digest:raise ValueError('Cache hash differs')
        return {c:np.load(out/f'frames{c}.npy',mmap_mode='r',allow_pickle=False) for c in (16,32)}
    # Completed individual rows survive an interrupted decode; each is keyed to a full original hash.
    progress_file=out/'cache-progress.json'
    if progress_file.exists():
        saved=json.loads(progress_file.read_text())
        if saved['contract']!=contract:raise ValueError('Incomplete cache belongs to different inputs')
        complete=saved['complete']
        images={c:np.lib.format.open_memmap(out/f'frames{c}.npy',mode='r+') for c in (16,32)}
    else:
        if any((out/f'frames{c}.npy').exists() for c in (16,32)):raise ValueError('Unrecorded cache exists')
        if shutil.disk_usage(out).free<8*1024**3+len(records)*48*128*128*3:raise ValueError('Keep 8 GiB plus caches free')
        images={c:np.lib.format.open_memmap(out/f'frames{c}.npy',mode='w+',dtype=np.uint8,shape=(len(records),c,128,128,3)) for c in (16,32)}
        complete={};write(progress_file,{'contract':contract,'complete':complete})
    for i,r in enumerate(records):
        if str(i) in complete:
            if complete[str(i)]['original_sha256']!=r['sha256']:raise ValueError('Decoded original differs')
            for c in images:
                digest=hashlib.sha256(images[c][i].tobytes()).hexdigest()
                if complete[str(i)]['frame_sha256'][str(c)]!=digest:raise ValueError('Partial cached frames changed')
            continue
        frames,detail=decode_samples((root/r['path']).read_bytes())
        for c in images:images[c][i]=frames[c];images[c].flush()
        complete[str(i)]={'id':r['id'],'original_sha256':r['sha256'],**detail,
            'frame_sha256':{str(c):hashlib.sha256(images[c][i].tobytes()).hexdigest() for c in images}}
        write(progress_file,{'contract':contract,'complete':complete})
        if (i+1)%10==0:print(json.dumps({'decoded':i+1,'total':len(records),'cache_frames':[16,32]}),flush=True)
    write(index,{'contract':contract,'sha256':{str(c):file_hash(out/f'frames{c}.npy') for c in images},'completed_originals':len(complete)})
    return images


def train(images,records,labels,root,out,cfg,max_epochs=30):
    if out.exists():raise ValueError('Never overwrite an experiment')
    out.mkdir();torch.manual_seed(SEED);np.random.seed(SEED);torch.use_deterministic_algorithms(True)
    model=make_regularized_model(labels,cfg['dropout']);initial={k:v.clone() for k,v in model.state_dict().items()}
    targets=torch.tensor([labels.index(r['label']) for r in records]);fitting=[i for i,r in enumerate(records) if r['publisher_split']=='train']
    val=[i for i,r in enumerate(records) if r['publisher_split']=='val'];start=time.perf_counter()
    opt=torch.optim.AdamW(model.parameters(),lr=.003,weight_decay=cfg['weight_decay'])
    history=[];best=None;best_score=(-1.,-float('inf'));best_epoch=0;stale=0
    for epoch in range(1,max_epochs+1):
        model.train();loss_total=0.;correct=0
        for batch in torch.randperm(len(fitting)).split(6):
            ids=[fitting[int(i)] for i in batch];opt.zero_grad(set_to_none=True)
            logits=model(features(images,ids));loss=torch.nn.functional.cross_entropy(logits,targets[ids])
            if not torch.isfinite(loss):raise ValueError('Nonfinite training loss')
            loss.backward()
            if not all(p.grad is not None and torch.isfinite(p.grad).all() for p in model.parameters()):raise ValueError('Nonfinite gradients')
            opt.step();loss_total+=float(loss.detach())*len(ids);correct+=int((logits.argmax(-1)==targets[ids]).sum())
        row={'epoch':epoch,'training_optimization_cross_entropy':loss_total/len(fitting),'training_optimization_accuracy':correct/len(fitting)}
        if cfg['early_stopping']:
            metrics=evaluate(model,images,targets,val,labels);score=(metrics['macro_f1'],-metrics['cross_entropy'])
            row.update(validation_macro_f1=metrics['macro_f1'],validation_accuracy=metrics['accuracy'],validation_cross_entropy=metrics['cross_entropy'])
            if score>best_score:
                # F1 is primary; CE breaks exact F1 ties. Patience resets only on F1 improvement.
                f1_improved=score[0]>best_score[0]+1e-6
                best_score=score;best=copy.deepcopy(model.state_dict());best_epoch=epoch
                stale=0 if f1_improved else stale+1
            else:stale+=1
        history.append(row)
        if epoch==1 or epoch%5==0:print(json.dumps({'experiment':cfg['id'],**row}),flush=True)
        if cfg['early_stopping'] and epoch>=15 and stale>=8:break
    if cfg['early_stopping']:model.load_state_dict(best)
    else:best_epoch=epoch
    after={'train':evaluate(model,images,targets,fitting,labels),'validation':evaluate(model,images,targets,val,labels)}
    torch.save(model.state_dict(),out/'model.pt')
    config={'model_family':FAMILY,**cfg,'side':128,'representation':'temporal_difference','labels':labels,
        'initialization':'random_no_pretrained_weights','training_dataset':'popsign_v1_0','pretrained_dependencies':[],
        'dataset_manifest_sha256':file_hash(root/'manifest.json'),'checkpoint_sha256':file_hash(out/'model.pt'),
        'seed':SEED,'max_epochs':max_epochs,'epochs_run':epoch,'selected_epoch':best_epoch,
        'batch_size':6,'optimizer':'AdamW','learning_rate':.003,'quality_validated':False,'production_promotion':False,
        'confidence_calibrated':False,'experimental_only':True,'sentence_translation_supported':False}
    write(out/'model.json',config);restored,_=load_checkpoint(out)
    repeated=evaluate(restored,images,targets,val,labels)
    if repeated['predictions']!=after['validation']['predictions']:raise ValueError('Saved predictions failed reload')
    report={'model':config,'after':after,'history':history,'training_examples':len(fitting),'validation_examples':len(val),
        'training_ids':[records[i]['id'] for i in fitting],'validation_ids':[records[i]['id'] for i in val],
        'checkpoint_roundtrip_passed':True,'test_examples_used':0,'validation_used_for_configuration_selection':True,
        'validation_used_for_epoch_selection':cfg['early_stopping'],'training_device':'cpu','threads':2,
        'trainable_parameters':sum(p.numel() for p in model.parameters()),
        'changed_parameter_tensors':sum(not torch.equal(v,initial[k]) for k,v in model.state_dict().items()),
        'elapsed_s':time.perf_counter()-start,'trained_at':datetime.now(timezone.utc).isoformat(),
        'peak_process_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin' else 1024),
        'peak_memory_scope':'cumulative_training_process_including_all_caches_and_previous_runs',
        'linguistic_review_completed':False,'real_time_camera_validated':False,'production_promotion':False}
    write(out/'report.json',report);return report


def profile(model,images,index):
    x=features(images,[index]);model.eval();times=[]
    with torch.inference_mode():
        for _ in range(5):model(x)
        for _ in range(30):
            t=time.perf_counter();model(x);times.append((time.perf_counter()-t)*1000)
    return {'median_ms':float(np.median(times)),'p95_ms':float(np.percentile(times,95)),
        'batch_size':1,'warmups':5,'repetitions':30,'scope':'warm_model_only_excludes_decode_capture_network'}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data',type=Path,default=Path('data/local/popsign-vocabulary-expanded-2026-11-27'))
    p.add_argument('--output',type=Path,default=Path('data/local/models/popsign-participant-regularization-2026-11-27'))
    a=p.parse_args();root,out=a.data.resolve(),a.output.resolve()
    if out.is_relative_to(root):p.error('Keep outputs outside the source dataset')
    out.mkdir(parents=True,exist_ok=True)
    if (out/'comparison.json').exists():p.error('Completed experiments exist; do not overwrite')
    records=checked_vocabulary_records(root);manifest=json.loads((root/'manifest.json').read_text())
    qa=json.loads((root/'quality-report.json').read_text())
    if qa['dataset_manifest_sha256']!=file_hash(root/'manifest.json') or qa['failures'] or qa['records_checked']!=len(records):
        p.error('Technical QA must pass on this exact dataset')
    if file_hash(root/'test-metadata-lock.json')!=manifest['test_metadata_lock_sha256']:p.error('Test lock changed')
    plan=json.loads(Path('ml/popsign-participant-regularization-plan-2026-11-27.json').read_text())
    if plan['experiments']!=CONFIGS or plan['max_epochs']!=30:p.error('Code differs from pinned experiment plan')
    torch.set_num_threads(2)
    write(out/'environment.json',{'python':sys.version,'platform':platform.platform(),'torch':str(torch.__version__),
        'numpy':np.__version__,'av':av.__version__,'command':sys.argv,'plan_sha256':file_hash(Path('ml/popsign-participant-regularization-plan-2026-11-27.json')),
        'code_sha256':{str(x):file_hash(x) for x in [Path(__file__),Path('src/neosignis/training/regularized_vocabulary.py'),Path('src/neosignis/training/popsign_model.py'),Path('src/neosignis/training/classification_metrics.py')]}})
    cache=caches(root,out,records);labels=manifest['labels'];reports={}
    for cfg in CONFIGS:
        path=out/cfg['id']
        if (path/'report.json').exists():reports[cfg['id']]=json.loads((path/'report.json').read_text())
        else:reports[cfg['id']]=train(cache[cfg['frames']],records,labels,root,path,cfg)
    comparisons=[]
    for cfg in CONFIGS:
        name=cfg['id'];r=reports[name]
        if r['model']['dataset_manifest_sha256']!=file_hash(root/'manifest.json'):raise ValueError('Previous report differs')
        model,config=load_checkpoint(out/name);timing=profile(model,cache[cfg['frames']],0)
        write(out/name/'latency.json',timing)
        comparisons.append({'experiment':name,'train_accuracy':r['after']['train']['accuracy'],
            'validation_accuracy':r['after']['validation']['accuracy'],'validation_correct':r['after']['validation']['correct'],
            'validation_macro_f1':r['after']['validation']['macro_f1'],'epochs_run':config['epochs_run'],
            'selected_epoch':config['selected_epoch'],'checkpoint_sha256':config['checkpoint_sha256'],'latency':timing,
            'peak_process_rss_bytes':r['peak_process_rss_bytes']})
    majority=classification_metrics([labels.index(r['label']) for r in records if r['publisher_split']=='val'],[0]*sum(r['publisher_split']=='val' for r in records),labels)
    selected=max(comparisons,key=lambda r:(r['validation_macro_f1'],r['validation_accuracy'],-r['latency']['median_ms']))
    comparison={'status':'completed_experimental_not_promoted','experiments':comparisons,'selected_experiment':selected['experiment'],
        'dataset_manifest_sha256':file_hash(root/'manifest.json'),'majority_baseline':majority,
        'selection_used_validation':True,'test_examples_used':0,'linguistic_review_completed':False,
        'confidence_calibrated':False,'unsupported_sign_rejection_evaluated':False,'production_promotion':False}
    write(out/'comparison.json',comparison)
    write(out/'selection.json',{'selected_experiment':selected['experiment'],'checkpoint':str(out/selected['experiment']/'model.pt'),
        'checkpoint_sha256':selected['checkpoint_sha256'],'validation_used_for_selection':True,'production_promotion':False})
    print(json.dumps(comparison,indent=2),flush=True)


if __name__=='__main__':main()
