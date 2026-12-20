"""Opt-in, unverified three-sign preview and attributed dataset reference playback.

This adapter never promotes the failed checkpoint, claims sentence translation,
or treats reference videos as a production signing avatar.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import re


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class CallLanguage:
    def __init__(self, catalog_root, model_record):
        self.root = Path(catalog_root).resolve()
        self.record = json.loads(Path(model_record).read_text())
        self.catalog = json.loads((self.root / 'catalog.json').read_text())
        self.version = sha(self.root / 'catalog.json')
        if (self.catalog.get('schema_version') != 'neosignis.call-reference-catalog.v1'
                or self.catalog.get('labels') != ['hello', 'yes', 'no']):
            raise ValueError('Unsupported reference catalog')
        self.assets = {}
        for asset in self.catalog['assets']:
            path = self.root / asset['path']
            if (asset['label'] not in self.catalog['labels'] or asset['source_partition'] != 'train'
                    or path.is_symlink() or path.parent != self.root or not path.is_file()
                    or not 0 < path.stat().st_size <= 16 * 1024**2
                    or path.stat().st_size != asset['bytes'] or sha(path) != asset['sha256']
                    or asset['license_url'] != 'https://creativecommons.org/licenses/by/4.0/'):
                raise ValueError('Reference identity/source/license mismatch')
            self.assets[asset['id']] = asset
        if len(self.assets) != 3 or {a['label'] for a in self.assets.values()} != {'hello', 'yes', 'no'}:
            raise ValueError('Reference catalog must cover exactly three labels')
        self.backend = None

    def public_asset(self, asset):
        return {key: asset[key] for key in ('id', 'label', 'text', 'attribution', 'license_url', 'data_card_url', 'changes')}

    def capabilities(self):
        available = all(importlib.util.find_spec(name) for name in ('numpy', 'av', 'torch'))
        return {'sign_to_text': {'available': available, 'mode': 'unverified_preview',
                                'labels': ['hello', 'yes', 'no'], 'quality_validated': False,
                                'validation_correct': self.record['validation_correct'],
                                'validation_examples': self.record['validation_examples'],
                                'max_duration_ms': 5000, 'max_bytes': 8 * 1024**2},
                'text_to_sign': {'available': True, 'mode': 'isolated_dataset_reference',
                                 'catalog_version': self.version,
                                 'assets': [self.public_asset(a) for a in self.assets.values()],
                                 'sentence_translation_supported': False,
                                 'production_renderer_approved': False}}

    def preview(self, payload, mime):
        from .training.popsign_model import PopSignBackend
        model_root = Path(__file__).resolve().parents[2] / self.record['local_model_directory']
        if sha(model_root / 'model.pt') != self.record['checkpoint_sha256']:
            raise ValueError('Model identity changed')
        if self.backend is None:
            self.backend = PopSignBackend(model_root)
        # Deliberately separate from the approved recognizer. The caller must
        # acknowledge experimental mode and the response stays unverified.
        result = self.backend.analyze(payload, mime, lambda _: None, max_duration_s=6)
        return result

    def render(self, text):
        if not isinstance(text, str) or len(text) > 64:
            raise ValueError('Use hello, yes or no as a complete isolated message')
        label = re.sub(r'[.!?]+$', '', text.strip().lower())
        asset = next((a for a in self.assets.values() if a['label'] == label), None)
        if asset is None:
            raise ValueError('Only hello, yes and no have reference playback; sentences are not supported')
        return {'catalog_version': self.version, 'asset': self.public_asset(asset),
                'mode': 'isolated_dataset_reference', 'production_renderer_approved': False}

    def media(self, asset_id):
        asset = self.assets.get(asset_id)
        if asset is None:
            raise ValueError('Unknown reference')
        path = self.root / asset['path']
        if path.is_symlink() or sha(path) != asset['sha256']:
            raise ValueError('Reference identity changed')
        return path
