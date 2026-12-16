"""In-call language tools backed by Neosignis recordings."""
import importlib.util
import json
from pathlib import Path
from string import ascii_uppercase

from .call_language import sha


def normalized(text):
    return ' '.join(text.casefold().split()).rstrip('.!?').rstrip()


class ProprietaryCallLanguage:
    def __init__(self, model_root, playback_root=None):
        self.model_root = Path(model_root)
        self.model = None
        self.metrics = {}
        if ((self.model_root / 'model.pt').is_file()
                and all(importlib.util.find_spec(name) for name in ('numpy', 'av', 'torch'))):
            report = json.loads((self.model_root / 'report.json').read_text())
            self.metrics = report['evaluation_metrics']

        self.assets = {}
        self.version = ''
        self.playback_root = Path(playback_root).resolve() if playback_root else None
        if self.playback_root:
            catalog_path = self.playback_root / 'catalog.json'
            catalog = json.loads(catalog_path.read_text())
            if catalog['schema_version'] != 'neosignis.approved-asl-playback.v1':
                raise ValueError('Unsupported ASL playback catalog')
            self.version = sha(catalog_path)
            phrases = set()
            for asset in catalog['assets']:
                phrase = normalized(asset['text'])
                if (not phrase or len(asset['text']) > 200 or phrase in phrases
                        or not isinstance(asset['id'], str) or not asset['id'].isascii()
                        or not asset['id'].isalnum() or len(asset['id']) > 64
                        or asset['id'] in self.assets or asset.get('approved_for_call_playback') is not True):
                    raise ValueError('Invalid or unapproved ASL playback entry')
                self.asset_path(asset)
                self.assets[asset['id']] = asset
                phrases.add(phrase)

    def asset_path(self, asset):
        path = self.playback_root / asset['path']
        if (path.parent != self.playback_root or path.suffix.lower() != '.mp4' or path.is_symlink()
                or not path.is_file() or not 0 < path.stat().st_size <= 16 * 1024**2
                or sha(path) != asset['sha256']):
            raise ValueError('Invalid ASL playback video')
        return path

    @staticmethod
    def public_asset(asset):
        return {'id': asset['id'], 'label': asset['text'], 'text': asset['text']}

    def capabilities(self):
        return {
            'sign_to_text': {
                'available': bool(self.metrics), 'mode': 'isolated_letter',
                'labels': list(ascii_uppercase), 'quality_validated': False,
                'validation_correct': self.metrics.get('correct', 0),
                'validation_examples': self.metrics.get('examples', 0),
                'max_duration_ms': 5000, 'max_bytes': 8 * 1024**2,
            },
            'text_to_sign': {
                'available': bool(self.assets), 'mode': 'approved_phrase_playback',
                'catalog_version': self.version,
                'assets': [self.public_asset(asset) for asset in self.assets.values()],
                'sentence_translation_supported': False, 'production_renderer_approved': False,
            },
        }

    def preview(self, payload, mime):
        from .training.alphabet_preview import AlphabetPreview
        if self.model is None:
            self.model = AlphabetPreview(self.model_root)
        candidate = self.model.predict(payload, mime, allow_audio=False, max_duration_s=6)
        return {'disposition': 'needs_review', 'reason': 'isolated_letter_preview',
                'candidate_text': candidate, 'quality_validated': False}

    def render(self, text):
        if not isinstance(text, str) or len(text) > 200:
            raise ValueError('Unsupported ASL phrase')
        phrase = normalized(text)
        for asset in self.assets.values():
            if normalized(asset['text']) == phrase:
                return {'catalog_version': self.version, 'asset': self.public_asset(asset),
                        'mode': 'approved_phrase_playback', 'production_renderer_approved': False}
        raise ValueError('No approved ASL playback matches this phrase')

    def media(self, asset_id):
        if asset_id not in self.assets:
            raise ValueError('Unknown ASL video')
        return self.asset_path(self.assets[asset_id])
