import tempfile
from pathlib import Path
import unittest

from fastapi.testclient import TestClient

from neosignis.calls import create_app


class CallRoomTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.app = create_app(clock=lambda: self.now, ice_servers=[])
        self.client = TestClient(self.app)
        self.base = {'X-Neosignis-Call': '1', 'Origin': 'http://127.0.0.1:5173'}

    def create(self):
        response = self.client.post('/call-api/rooms', headers=self.base)
        self.assertEqual(response.status_code, 201)
        return response.json()

    def headers(self, room, role, connection=''):
        return self.base | {'Authorization': 'Bearer ' + room['token' if role == 'host' else 'invite_token'],
                            'X-Call-Connection': connection}

    def join(self, room, role):
        response = self.client.post(f'/call-api/rooms/{room["room"]}/join', headers=self.headers(room, role))
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_two_seats_and_guest_invitation_does_not_grant_host_access(self):
        room = self.create()
        host, guest = self.join(room, 'host'), self.join(room, 'guest')
        self.assertEqual(host['role'], 'host')
        self.assertEqual(guest['role'], 'guest')
        self.assertIsNone(guest['invite_token'])
        self.assertEqual(guest['peer'], host['connection'])
        duplicate = self.client.post(f'/call-api/rooms/{room["room"]}/join', headers=self.headers(room, 'guest'))
        self.assertEqual(duplicate.status_code, 409)

    def test_room_tokens_and_origins_are_required(self):
        room, other = self.create(), self.create()
        path = f'/call-api/rooms/{room["room"]}/join'
        self.assertEqual(self.client.post(path, headers=self.headers(other, 'guest')).status_code, 404)
        self.assertEqual(self.client.post(path, headers=self.base).status_code, 404)
        self.assertEqual(self.client.post(path + '?token=' + room['token'], headers=self.base).status_code, 404)
        self.assertEqual(self.client.post(path, headers=self.headers(room, 'host') | {'Origin': 'https://unrelated.example'}).status_code, 403)
        self.assertEqual(self.client.post('/call-api/rooms').status_code, 403)

    def test_signals_only_reach_the_other_member_of_the_same_room(self):
        room = self.create()
        host, guest = self.join(room, 'host'), self.join(room, 'guest')
        url = f'/call-api/rooms/{room["room"]}'
        signal = {'type': 'offer', 'sdp': 'v=0\r\n'}
        self.assertEqual(self.client.post(url + '/signal', headers=self.headers(room, 'host', host['connection']), json=signal).status_code, 200)
        event = self.client.get(url + '/events', headers=self.headers(room, 'guest', guest['connection'])).json()['events'][0]
        self.assertEqual(event, {'type': 'signal', 'peer': host['connection'], 'signal': signal})
        self.assertEqual(self.client.get(url + '/events', headers=self.headers(room, 'guest', host['connection'])).status_code, 409)
        wrong_role = self.client.post(url + '/signal', headers=self.headers(room, 'guest', guest['connection']), json=signal)
        self.assertEqual(wrong_role.status_code, 422)

    def test_signal_payloads_are_bounded_and_chat_is_not_stored_by_signaling(self):
        room = self.create(); host = self.join(room, 'host'); self.join(room, 'guest')
        path, headers = f'/call-api/rooms/{room["room"]}/signal', self.headers(room, 'host', host['connection'])
        for payload in [{'type': 'text', 'text': 'private conversation'},
                        {'type': 'offer', 'sdp': 'v=0', 'extra': 'rejected'},
                        {'type': 'candidate', 'candidate': {'candidate': 'candidate:1', 'sdpMLineIndex': 999}}]:
            self.assertEqual(self.client.post(path, headers=headers, json=payload).status_code, 422)
        self.assertEqual(self.client.post(path, headers=headers, content=b'x' * 65537).status_code, 413)

    def test_stale_session_cannot_remove_a_rejoined_seat(self):
        room = self.create(); old = self.join(room, 'host')
        self.now = 61
        new = self.join(room, 'host')
        self.assertNotEqual(old['connection'], new['connection'])
        response = self.client.post(f'/call-api/rooms/{room["room"]}/leave', headers=self.headers(room, 'host', old['connection']))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.app.state.rooms[room['room']].members['host'].id, new['connection'])

    def test_leave_notifies_partner_and_room_expires(self):
        room = self.create(); host, guest = self.join(room, 'host'), self.join(room, 'guest')
        path = f'/call-api/rooms/{room["room"]}'
        self.client.post(path + '/leave', headers=self.headers(room, 'host', host['connection']))
        events = self.client.get(path + '/events', headers=self.headers(room, 'guest', guest['connection'])).json()['events']
        self.assertEqual(events[0], {'type': 'peer_left', 'peer': host['connection']})
        self.now = 3601
        self.assertEqual(self.client.post(path + '/join', headers=self.headers(room, 'host')).status_code, 404)

    def test_creation_rate_is_bounded(self):
        for _ in range(10):
            self.create()
        self.assertEqual(self.client.post('/call-api/rooms', headers=self.base).status_code, 429)

    def test_public_static_server_does_not_expose_training_or_local_api(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'public').mkdir(); (root / 'public/index.html').write_text('<h1>Call</h1>')
            (root / 'private-model.pt').write_text('not public')
            client = TestClient(create_app(static_dir=root / 'public'))
            self.assertEqual(client.get('/').status_code, 200)
            for path in ['/research/status', '/engine/v1/capabilities', '/private-model.pt', '/data/local/manifest.json']:
                self.assertEqual(client.get(path).status_code, 404)


if __name__ == '__main__':
    unittest.main()
