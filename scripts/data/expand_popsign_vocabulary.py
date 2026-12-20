"""Add participants to a new vocabulary version; preserve all parent fitting and test metadata.

Plan only reads publisher training TAR headers. Acquisition is separately bounded,
reuses source-hash-verified local/S3 objects and never reads a test video body.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tarfile
import threading

from download_popsign_subset import BASE, MAX_CLIP, member_name
from expand_popsign import write_json
from grow_popsign_training import PersistentBudget, ResilientRanges
from migrate_datasets_s3 import S3
from neosignis.training.popsign_data import file_hash, filename_identity, metadata_map
from neosignis.training.popsign_vocabulary import checked_vocabulary_records

SEED = 'neosignis-vocabulary-participants-2026-11-27'
FLOOR = 8 * 1024**3


def missing_participants(records, metadata, label, count):
    kept = {r['signer_id'] for r in records if r['label'] == label and r['publisher_split'] == 'train'}
    available = {v['signer_id'] for v in metadata.values()}
    if len(kept) > count or len(available) < count:
        raise ValueError('Target exceeds publisher participant coverage or removes parents')
    ordered = sorted(available - kept, key=lambda x: hashlib.sha256((SEED + label + x).encode()).hexdigest())
    return ordered[:count - len(kept)]


def select_missing(reader, label, metadata, wanted):
    found, seen = {}, set()
    with tarfile.open(fileobj=reader, mode='r:') as archive:
        for index, member in enumerate(archive):
            if index >= 2000:raise ValueError('Training TAR header bound exceeded')
            name = member_name(member, label)
            if member.isdir():continue
            identity = filename_identity(member.name, label)
            if metadata.get(name.name) != identity or member.name in seen:
                raise ValueError('Archive identity differs from frozen publisher metadata')
            seen.add(member.name)
            person = identity['signer_id']
            if person in wanted and person not in found and 0 < member.size <= MAX_CLIP:
                found[person] = {'label': label, 'publisher_split': 'train', **identity,
                    'source_member': member.name, 'archive_offset': member.offset_data,
                    'bytes': member.size, 'source_url': BASE + f'train/{label}.tar'}
                if set(found) == set(wanted):return list(found.values())
    raise ValueError('Not enough size-eligible recordings for selected training participants')


def plan(args):
    parent, root = args.parent.resolve(), args.output.resolve()
    original = json.loads((parent/'manifest.json').read_text())
    records = checked_vocabulary_records(parent)
    parent_sha = file_hash(parent/'manifest.json')
    if root == parent or root.is_relative_to(parent):raise ValueError('Use a new sibling dataset version')
    root.mkdir(parents=True, exist_ok=True)
    plan_file = root/'expansion-plan.json'
    if plan_file.exists():
        saved = json.loads(plan_file.read_text())
        if saved['parent_manifest_sha256'] != parent_sha or saved['target_per_word'] != args.train_per_word:
            raise ValueError('Existing expansion plan differs')
        return saved
    if shutil.disk_usage(root).free < FLOOR + args.max_new_mib*1024**2 + 3*MAX_CLIP:
        raise ValueError('Keep 8 GiB plus the bounded acquisition free')
    migration_path = Path('data/local/cloud-migration-2026-11-26/manifest.json')
    migration = json.loads(migration_path.read_text())
    progress = json.loads(migration_path.with_name('progress.json').read_text())
    cloud = {r['sha256']: r for r in migration['records'] if r['scope']=='popsign-expanded-2026-11-25'}
    older = Path('data/local/popsign-expanded-2026-11-25')
    candidates = json.loads((older/'manifest.json').read_text())['records']
    cache_dir=root/'selection';cache_dir.mkdir(exist_ok=True)
    mutex=threading.RLock()
    class Budget(PersistentBudget):
        def reserve(self,size):
            with mutex:super().reserve(size)
    budget=Budget(128*1024**2,root/'header-budget.json',{})
    def one_label(label):
        metadata=metadata_map((parent/'provenance'/f'{label}.html').read_text(),label)['train']
        wanted=missing_participants(records,metadata,label,args.train_per_word)
        entries=[]
        for person in wanted:
            known=sorted((r for r in candidates if r['label']==label and r['publisher_split']=='train'
                          and r['signer_id']==person),key=lambda r:hashlib.sha256((SEED+r['source_member']).encode()).hexdigest())
            if known:
                r=copy.deepcopy(known[0])
                if metadata.get(Path(r['source_member']).name)!=filename_identity(r['source_member'],label):
                    raise ValueError('Known training record absent from publisher partition')
                obj=cloud.get(r['sha256']); receipt=progress['verified_objects'].get(obj['key']) if obj else None
                if not receipt or receipt['sha256']!=r['sha256'] or obj['bytes']!=r['bytes']:
                    raise ValueError('Missing verified S3 ancestry for known training clip')
                r['local_reuse_path']=str(older/r['path'])
                r['cloud_object']={'key':obj['key'],'version_id':receipt['version_id'],'sha256':r['sha256'],'bytes':r['bytes']}
                entries.append(r)
        remaining=set(wanted)-{r['signer_id'] for r in entries}
        if remaining:
            with ResilientRanges(BASE+f'train/{label}.tar',budget) as reader:
                index=cache_dir/f'train-{label}.json'
                if index.exists():
                    cached=json.loads(index.read_text())
                    if cached['source']!=reader.source or set(cached['wanted'])!=remaining:
                        raise ValueError('Archive source/selection changed on resume')
                    found=cached['records']
                else:
                    found=select_missing(reader,label,metadata,remaining)
                    write_json(index,{'source':reader.source,'wanted':sorted(remaining),'records':found})
                entries.extend(found)
        for r in entries:
            token=hashlib.sha256(r['source_member'].encode()).hexdigest()[:24]
            r.update(id=f'popsign-v1-train-{label}-{token}',path=f'videos/train/{label}/{token}.mp4')
        print(json.dumps({'planned_label':label,'kept_train':args.train_per_word-len(wanted),'additions':len(entries)}),flush=True)
        return entries
    with ThreadPoolExecutor(max_workers=3) as pool: additions=[r for rows in pool.map(one_label,original['labels']) for r in rows]
    new_bytes=sum(r['bytes'] for r in additions)
    if new_bytes>args.max_new_mib*1024**2:raise ValueError('Selected originals exceed the local growth cap')
    saved={'status':'exact_training_expansion_planned','created_at':datetime.now(timezone.utc).isoformat(),
        'parent':str(parent),'parent_manifest_sha256':parent_sha,'target_per_word':args.train_per_word,
        'frozen_test_metadata_sha256':file_hash(parent/'test-metadata-lock.json'),
        'parent_validation_ids':[r['id'] for r in records if r['publisher_split']=='val'],
        'seed':SEED,'additional_records':additions,'additional_video_bytes':new_bytes,
        's3_reusable_clips':sum('cloud_object' in r for r in additions),
        'publisher_clips':sum('cloud_object' not in r for r in additions),
        'new_video_cap_bytes':args.max_new_mib*1024**2,'transfer_cap_bytes':args.max_transfer_mib*1024**2,
        'labels':original['labels'],'test_video_bodies_requested':0,'human_review_completed':False}
    write_json(plan_file,saved)
    print(json.dumps({k:v for k,v in saved.items() if k not in ('additional_records','parent_validation_ids','labels')},indent=2),flush=True)
    return saved


def acquire(args):
    root=args.output.resolve(); selection=json.loads((root/'expansion-plan.json').read_text())
    parent=Path(selection['parent']);checked_vocabulary_records(parent)
    if file_hash(parent/'manifest.json')!=selection['parent_manifest_sha256']:raise ValueError('Parent changed')
    original=json.loads((parent/'manifest.json').read_text());mp=root/'manifest.json'
    if mp.exists():
        manifest=json.loads(mp.read_text())
        if manifest['growth_contract']['selection_sha256']!=file_hash(root/'expansion-plan.json'):
            raise ValueError('Resume contract differs')
        if manifest['status']=='selected_original_videos_downloaded':
            checked_vocabulary_records(root);return
    else:
        shutil.copytree(parent/'provenance',root/'provenance',dirs_exist_ok=False)
        shutil.copyfile(parent/'test-metadata-lock.json',root/'test-metadata-lock.json')
        manifest=copy.deepcopy(original)
        manifest.update(status='acquiring',created_at=datetime.now(timezone.utc).isoformat(),records=[],
            clips_per_label={'train':selection['target_per_word'],'val':original['clips_per_label']['val']},
            parent_directory=str(parent),parent_manifest_sha256=selection['parent_manifest_sha256'],
            acquisition_contract={'selection_sha256':file_hash(root/'expansion-plan.json')},
            growth_contract={'selection_sha256':file_hash(root/'expansion-plan.json')},
            selection='retain all parent fitting records; add hash-ordered training participants, one eligible recording each',
            new_video_bytes=0,model_trained=False,linguistic_review_completed=False,framing_review_completed=False)
        write_json(mp,manifest)
    mutex=threading.RLock();pending=0
    class Budget(PersistentBudget):
        def reserve(self,size):
            with mutex:super().reserve(size)
    budget=Budget(selection['transfer_cap_bytes'],root/'video-transfer-budget.json',{})
    cloud_plan=json.loads(Path('data/local/cloud-migration-2026-11-26/manifest.json').read_text())
    s3=S3(cloud_plan)
    @contextmanager
    def space(size):
        nonlocal pending
        with mutex:
            if shutil.disk_usage(root).free<FLOOR+pending+size:raise ValueError('Keep 8 GiB free; acquisition paused')
            pending+=size
        try:yield
        finally:
            with mutex:pending-=size
    def store(r,source=None,reader=None):
        with mutex:
            done=next((x for x in manifest['records'] if x['id']==r['id']),None)
        target=root/r['path']
        if target.is_symlink() or not target.resolve().is_relative_to(root):raise ValueError('Unsafe destination')
        if done:
            if file_hash(target)!=done['sha256']:raise ValueError('Completed original changed')
            return
        target.parent.mkdir(parents=True,exist_ok=True)
        temp=target.with_name(target.name+'.expansion-partial')
        if temp.is_symlink():raise ValueError('Unsafe temporary destination')
        origin='parent_hardlink' if source else 'publisher_exact_range'
        with space(0 if source else r['bytes']):
            if source:
                if source.is_symlink() or source.stat().st_size!=r['bytes'] or file_hash(source)!=r['sha256']:
                    raise ValueError('Reused local original changed')
                digest=r['sha256']
            else:
                if temp.exists():temp.unlink()
                known=Path(r['local_reuse_path']) if r.get('local_reuse_path') else None
                if known and known.exists():
                    if known.is_symlink() or file_hash(known)!=r['sha256']:raise ValueError('Known original changed')
                    os.link(known,temp);origin='existing_local_hardlink'
                elif r.get('cloud_object') and not args.source_only:
                    obj=r['cloud_object'];s3.get(obj['key'],temp,obj['version_id']);origin='verified_s3_version'
                else:
                    if reader is None:raise ValueError('Missing bounded publisher reader')
                    reader.seek(r['archive_offset']);payload=reader.read(r['bytes'])
                    if len(payload)!=r['bytes'] or payload[4:8]!=b'ftyp':raise ValueError('Invalid original MP4 range')
                    temp.write_bytes(payload)
                digest=file_hash(temp)
                if temp.stat().st_size!=r['bytes'] or ('sha256' in r and digest!=r['sha256']):
                    raise ValueError('Restored original differs; target preserved')
            with mutex:
                if digest in {x['sha256'] for x in manifest['records']}:raise ValueError('Duplicate original content')
                if target.exists():
                    if file_hash(target)!=digest:raise ValueError('Different existing destination')
                    if temp.exists():temp.unlink()
                elif source:os.link(source,target)
                else:temp.replace(target)
                row={k:v for k,v in r.items() if k not in ('cloud_object','local_reuse_path')}
                row.update(sha256=digest,acquisition_origin=origin,
                    semantic_review='publisher_label_not_independently_reviewed',framing_review='pending')
                manifest['records'].append(row)
                manifest['new_video_bytes']+=0 if source else r['bytes']
                write_json(mp,manifest)
    for r in original['records']:store(r,source=parent/r['path'])
    def one_label(label):
        rows=[r for r in selection['additional_records'] if r['label']==label]
        # A source reader is needed only for missing public originals or explicit source fallback.
        need=any((not r.get('cloud_object') or args.source_only) and not (root/r['path']).exists() for r in rows)
        reader=ResilientRanges(BASE+f'train/{label}.tar',budget) if need else None
        try:
            cache=root/'selection'/f'train-{label}.json'
            if reader and cache.exists() and json.loads(cache.read_text())['source']!=reader.source:
                raise ValueError('Pinned source archive changed')
            for r in rows:store(r,reader=reader)
        finally:
            if reader:reader.close()
        print(json.dumps({'acquired_label':label,'train_per_word':selection['target_per_word']}),flush=True)
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(one_label,selection['labels']))
        manifest['records'].sort(key=lambda r:(r['publisher_split'],selection['labels'].index(r['label']),r['source_member']))
        actual_val=[r for r in manifest['records'] if r['publisher_split']=='val']
        assert [r['id'] for r in actual_val]==selection['parent_validation_ids']
        manifest.pop('error',None)
        manifest.update(status='selected_original_videos_downloaded',local_video_bytes=sum(r['bytes'] for r in manifest['records']))
        write_json(mp,manifest);checked_vocabulary_records(root)
        assert file_hash(root/'test-metadata-lock.json')==selection['frozen_test_metadata_sha256']
        assert file_hash(parent/'manifest.json')==selection['parent_manifest_sha256']
        print('COMPLETE: expanded training only; original validation and test reservations unchanged',flush=True)
    except Exception as e:
        manifest.update(status='incomplete',error=str(e));write_json(mp,manifest);raise


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['plan','acquire'])
    p.add_argument('--parent',type=Path,default=Path('data/local/popsign-vocabulary-15-2026-11-25'))
    p.add_argument('--output',type=Path,default=Path('data/local/popsign-vocabulary-expanded-2026-11-27'))
    p.add_argument('--train-per-word',type=int,default=23)
    p.add_argument('--max-new-mib',type=int,default=1536)
    p.add_argument('--max-transfer-mib',type=int,default=2048)
    p.add_argument('--source-only',action='store_true',help='Exact publisher ranges for cloud-backed missing clips if AWS login remains unavailable')
    a=p.parse_args()
    if not 8<=a.train_per_word<=31 or not 1<=a.max_new_mib<=1536 or not 1<=a.max_transfer_mib<=2048:
        p.error('Keep the authorized participant and storage/transfer bounds')
    plan(a) if a.command=='plan' else acquire(a)
