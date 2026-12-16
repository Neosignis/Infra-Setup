"""Versioned multiword fitting data; independent of the three-sign checkpoints.

The test reservation contains publisher filenames only. Test video bytes are
neither acquired nor required by this loader.
"""
import json
from pathlib import Path
import re

from .popsign_data import assert_disjoint, file_hash, filename_identity, metadata_map

SCHEMA = 'neosignis.popsign-vocabulary.v1'
MODEL_FAMILY = 'popsign_rgb_vocabulary_v1'
LABELS = ('hello', 'yes', 'no', 'bye', 'please', 'thankyou', 'water', 'drink',
          'food', 'wait', 'where', 'who', 'why', 'finish', 'happy')


def load_vocabulary_checkpoint(root):
    """Explicit experiment loader; the existing call backend rejects this family."""
    import torch
    from .popsign_model import FRAMES, SIDE, make_model
    root = Path(root)
    config = json.loads((root / 'model.json').read_text())
    labels = config.get('labels', [])
    if (config.get('model_family') != MODEL_FAMILY or not isinstance(labels, list)
            or not 2 <= len(labels) <= 250 or len(set(labels)) != len(labels)
            or any(not isinstance(s, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', s) for s in labels)
            or config.get('initialization') != 'random_no_pretrained_weights'
            or config.get('training_dataset') != 'popsign_v1_0'
            or config.get('pretrained_dependencies') != []
            or config.get('frames') != FRAMES or config.get('side') != SIDE
            or file_hash(root / 'model.pt') != config.get('checkpoint_sha256')):
        raise ValueError('Expected a pinned PopSign vocabulary scratch checkpoint')
    model = make_model(label_count=len(labels))
    model.load_state_dict(torch.load(root / 'model.pt', map_location='cpu', weights_only=True), strict=True)
    return model.eval(), config


def checked_vocabulary_records(root):
    root = Path(root).resolve()
    manifest = json.loads((root / 'manifest.json').read_text())
    labels = manifest.get('labels', [])
    if (manifest.get('schema_version') != SCHEMA
            or manifest.get('dataset') != 'popsign_v1_0'
            or manifest.get('category') != 'game'
            or manifest.get('published_license') != 'CC BY 4.0'
            or manifest.get('status') != 'selected_original_videos_downloaded'
            or not 2 <= len(labels) <= 250 or len(set(labels)) != len(labels)
            or any(not re.fullmatch(r'[A-Za-z0-9_-]+', s) for s in labels)):
        raise ValueError('Expected a completed versioned PopSign vocabulary')
    lock_path = root / 'test-metadata-lock.json'
    if lock_path.is_symlink() or file_hash(lock_path) != manifest['test_metadata_lock_sha256']:
        raise ValueError('Test metadata lock changed')
    lock = json.loads(lock_path.read_text())
    if lock.get('status') != 'publisher_metadata_reserved_no_video_acquired' or lock.get('labels') != labels:
        raise ValueError('Unexpected test metadata reservation')
    maps, reserved = {}, []
    for label in labels:
        page = root / 'provenance' / f'{label}.html'
        if page.is_symlink() or file_hash(page) != manifest['metadata_sha256'][label]:
            raise ValueError('Publisher metadata changed')
        maps[label] = metadata_map(page.read_text(), label)
        reserved.extend({'label': label, 'source_member': name, **identity}
                        for name, identity in sorted(maps[label]['test'].items()))
    if lock.get('reserved_records') != reserved:
        raise ValueError('Test metadata reservation differs from publisher records')
    groups = {s: {i['signer_id'] for m in maps.values() for i in m[s].values()}
              for s in ('train', 'val', 'test')}
    assert_disjoint(groups, 'publisher participant across vocabulary')
    records = manifest['records']
    for key in ('id', 'path', 'sha256'):
        if len({r[key] for r in records}) != len(records):
            raise ValueError('Duplicate vocabulary record/content')
    for record in records:
        label, split = record['label'], record['publisher_split']
        if label not in labels or split not in ('train', 'val'):
            raise ValueError('Unsupported label or fitting partition')
        identity = filename_identity(record['source_member'], label)
        if (maps[label][split].get(Path(record['source_member']).name) != identity
                or any(record[k] != identity[k] for k in identity)):
            raise ValueError('Fitting identity absent from publisher partition')
        path = root / record['path']
        if (path.is_symlink() or not path.resolve().is_relative_to(root)
                or path.stat().st_size != record['bytes'] or file_hash(path) != record['sha256']):
            raise ValueError('Vocabulary fitting video changed or unsafe')
    for split in ('train', 'val'):
        for label in labels:
            selected = [r for r in records if r['publisher_split'] == split and r['label'] == label]
            if (len(selected) != manifest['clips_per_label'][split]
                    or len({r['signer_id'] for r in selected}) != len(selected)):
                raise ValueError('Unbalanced vocabulary or repeated participant')
    return records
