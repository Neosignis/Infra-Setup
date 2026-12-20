import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
from neosignis.call_language import CallLanguage
from neosignis.calls import create_app


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        assets = []
        for label in ['hello', 'yes', 'no']:
            path = self.root / f'{label}.mp4'
            path.write_bytes(b'fixture-reference-' + label.encode())
            assets.append(dict(id=label, label=label, text=label.capitalize() + '.', path=path.name,
                               source_partition='train', bytes=path.stat().st_size,
                               sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                               attribution='PopSign — attribution fixture', changes='Audio removed',
                               license_url='https://creativecommons.org/licenses/by/4.0/',
                               data_card_url='https://signdata.cc.gatech.edu/view/datasets/popsign_v1_0/'))
        self.catalog = dict(schema_version='neosignis.call-reference-catalog.v1', labels=['hello', 'yes', 'no'], assets=assets)
        self.record = self.root / 'record.json'
        self.record.write_text(json.dumps(dict(validation_correct=6, validation_examples=24)))
        self.write()

    def write(self):
        (self.root / 'catalog.json').write_text(json.dumps(self.catalog))

    def adapter(self):
        return CallLanguage(self.root, self.record)

    def test_exact_reference_lookup_keeps_private_paths_out_of_public_contract(self):
        language = self.adapter()
        result = language.render(' YES! ')
        self.assertEqual(result['asset']['text'], 'Yes.')
        self.assertNotIn('path', result['asset'])
        self.assertFalse(result['production_renderer_approved'])
        self.assertFalse(language.capabilities()['text_to_sign']['sentence_translation_supported'])
        self.assertFalse(language.capabilities()['sign_to_text']['quality_validated'])
        for text in ['hello yes', 'Please help me', 'helloworld', None]:
            with self.assertRaises(ValueError):
                language.render(text)

    def test_holdout_or_modified_media_cannot_become_references(self):
        self.catalog['assets'][0]['source_partition'] = 'test'; self.write()
        with self.assertRaises(ValueError): self.adapter()
        self.catalog['assets'][0]['source_partition'] = 'train'; self.write()
        language = self.adapter()
        (self.root / 'hello.mp4').write_bytes(b'replaced')
        with self.assertRaises(ValueError): language.media('hello')
        with self.assertRaises(ValueError): self.adapter()

    def test_symlinks_and_unknown_assets_are_rejected(self):
        language = self.adapter()
        with self.assertRaises(ValueError): language.media('../record.json')
        (self.root / 'hello.mp4').unlink()
        (self.root / 'hello.mp4').symlink_to(self.root / 'yes.mp4')
        with self.assertRaises(ValueError): self.adapter()


class FakeLanguage:
    result = dict(disposition='needs_review', reason='unverified_model', candidate_text='Hello.',
                  translated_text=None, confidence=None, quality_validated=False, segments=[], elapsed_s=0.01)

    def capabilities(self):
        return {'sign_to_text': {'available': True, 'labels': ['hello'], 'validation_correct': 6, 'validation_examples': 24}}

    def preview(self, payload, mime):
        return copy.deepcopy(self.result)

    def render(self, text):
        if text != 'hello': raise ValueError()
        return {'asset': {'text': 'Hello.'}}

    def media(self, asset_id):
        raise ValueError()


class CallLanguageRouteTests(unittest.TestCase):
    def setUp(self):
        self.language = FakeLanguage()
        self.app = create_app(language=self.language)
        self.client = TestClient(self.app)
        self.base = {'X-Neosignis-Call': '1'}
        room = self.client.post('/call-api/rooms', headers=self.base).json()
        self.url = f'/call-api/rooms/{room["room"]}'
        headers = self.base | {'Authorization': 'Bearer ' + room['token']}
        joined = self.client.post(self.url + '/join', headers=headers).json()
        self.headers = headers | {'X-Call-Connection': joined['connection'], 'Content-Type': 'video/webm',
                                  'X-Neosignis-Experimental': 'acknowledged'}

    def preview(self, **kwargs):
        return self.client.post(self.url + '/recognize-preview', headers=kwargs.pop('headers', self.headers), **kwargs)

    def test_room_lease_and_explicit_ack_are_required(self):
        self.assertEqual(self.preview(headers=self.base, content=b'fixture').status_code, 404)
        headers = self.headers.copy(); del headers['X-Neosignis-Experimental']
        self.assertEqual(self.preview(headers=headers, content=b'fixture').status_code, 400)
        self.assertEqual(self.preview(content=b'fixture').json()['candidate_text'], 'Hello.')
        self.client.post(self.url + '/leave', headers=self.headers)
        self.assertEqual(self.preview(content=b'fixture').status_code, 409)

    def test_size_format_busy_and_session_bounds(self):
        self.assertEqual(self.preview(content=b'').status_code, 422)
        self.assertEqual(self.preview(headers=self.headers | {'Content-Type': 'application/json'}, content=b'{}').status_code, 415)
        self.assertEqual(self.preview(content=b'x' * (8 * 1024**2 + 1)).status_code, 413)
        self.app.state.language_busy = True
        self.assertEqual(self.preview(content=b'fixture').status_code, 429)
        self.app.state.language_busy = False
        room = next(iter(self.app.state.rooms.values()))
        room.members['host'].previews = 30
        self.assertEqual(self.preview(content=b'fixture').status_code, 429)

    def test_backend_cannot_promote_guesses_or_invent_supported_sentences(self):
        for patch in [{'quality_validated': True}, {'confidence': 0.9}, {'candidate_text': 'I need help.'},
                      {'translated_text': 'Hello.'}, {'disposition': 'abstained'}]:
            self.language.result = FakeLanguage.result | patch
            self.assertEqual(self.preview(content=b'fixture').status_code, 422)

    def test_reference_routes_require_membership_and_reject_sentences(self):
        self.assertEqual(self.client.post(self.url + '/render-reference', headers=self.base, json={'text': 'hello'}).status_code, 404)
        self.assertEqual(self.client.post(self.url + '/render-reference', headers=self.headers, json={'text': 'hello'}).status_code, 200)
        for text in ['hello yes', 'I need help.']:
            self.assertEqual(self.client.post(self.url + '/render-reference', headers=self.headers, json={'text': text}).status_code, 422)
        self.assertEqual(self.client.get(self.url + '/reference/hello', headers=self.base).status_code, 404)
        self.assertEqual(self.client.get(self.url + '/reference/unknown', headers=self.headers).status_code, 404)


if __name__ == '__main__':
    unittest.main()
