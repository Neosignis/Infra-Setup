"""Ephemeral calls with optional bounded language preview; no captured clips/chat saved.

One process owns rooms. Capability tokens stay in URL fragments/client memory,
then Authorization headers; never in request paths or access logs.
"""
import asyncio
from collections import defaultdict, deque
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import secrets
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles


@dataclass
class Member:
    id: str
    seen: float
    events: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=128))
    polling: bool = False
    signals: int = 0
    previews: int = 0


@dataclass
class Room:
    expires: float
    tokens: dict
    invite: str
    members: dict = field(default_factory=dict)


def create_app(*, origins=None, ice_servers=None, static_dir=None, clock=time.monotonic, language=None):
    origins = set(origins if origins is not None else filter(None, os.getenv(
        'NEOSIGNIS_CALL_ORIGINS', 'http://127.0.0.1:5173,http://localhost:5173').split(',')))
    if ice_servers is None:
        ice_servers = json.loads(os.getenv('NEOSIGNIS_CALL_ICE_SERVERS',
                                          '[{"urls":"stun:stun.l.google.com:19302"}]'))
    relay = any(str(url).startswith(('turn:', 'turns:')) for s in ice_servers
                for url in ([s['urls']] if isinstance(s['urls'], str) else s['urls']))
    app = FastAPI(title='Neosignis call demo', docs_url=None, redoc_url=None, openapi_url=None)
    rooms, rates = {}, defaultdict(deque)
    app.state.rooms = rooms
    app.state.language_busy = False
    app.state.language_operations = set()
    guard = asyncio.Lock()

    @app.middleware('http')
    async def boundary(request, call_next):
        if request.url.path.startswith('/call-api/'):
            origin = request.headers.get('origin')
            if ((origin and origin not in origins) or request.headers.get('x-neosignis-call') != '1'):
                return JSONResponse({'detail': 'Same-origin call request required'}, 403)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Permissions-Policy'] = 'camera=(self), microphone=(self)'
        return response

    def enqueue(member, event):
        if member.events.full():
            raise HTTPException(429, 'Peer event queue is full; reconnect the call')
        member.events.put_nowait(event)

    def prune():
        now = clock()
        for key, room in list(rooms.items()):
            if now >= room.expires:
                del rooms[key]
                continue
            for role, member in list(room.members.items()):
                if now - member.seen > 60:
                    del room.members[role]
                    for other in room.members.values():
                        if not other.events.full():
                            enqueue(other, {'type': 'peer_left', 'peer': member.id})
        for ip, times in list(rates.items()):
            while times and now - times[0] > 60:
                times.popleft()
            if not times:
                del rates[ip]

    def authorize(room_id, request, *, joined=True):
        prune()
        room = rooms.get(room_id)
        token = request.headers.get('authorization', '').removeprefix('Bearer ')
        if room is None or not 20 <= len(token) <= 128:
            raise HTTPException(404, 'Call link unavailable or expired')
        digest = hashlib.sha256(token.encode()).hexdigest()
        role = next((r for r, h in room.tokens.items() if secrets.compare_digest(h, digest)), None)
        if not role:
            raise HTTPException(404, 'Call link unavailable or expired')
        member = room.members.get(role)
        if joined and (not member or request.headers.get('x-call-connection') != member.id):
            raise HTTPException(409, 'This call session ended; join again')
        if member and joined:
            member.seen = clock()
        return room, role, member

    @app.get('/healthz')
    def health():
        return {'status': 'alive', 'service': 'call_demo'}

    @app.post('/call-api/rooms', status_code=201)
    async def create(request: Request):
        async with guard:
            prune()
            ip = request.client.host if request.client else 'local'
            if len(rooms) >= 32 or len(rates[ip]) >= 10:
                raise HTTPException(429, 'Call creation limit reached; try again later')
            rates[ip].append(clock())
            room_id, host, guest = (secrets.token_urlsafe(n) for n in (16, 32, 32))
            rooms[room_id] = Room(clock() + 3600,
                                  {r: hashlib.sha256(t.encode()).hexdigest() for r, t in [('host', host), ('guest', guest)]}, guest)
            return {'room': room_id, 'token': host, 'invite_token': guest, 'expires_in_s': 3600}

    @app.post('/call-api/rooms/{room_id}/join')
    async def join(room_id: str, request: Request):
        async with guard:
            room, role, member = authorize(room_id, request, joined=False)
            if member:
                raise HTTPException(409, 'This seat is already in use. Close the other tab or wait for it to disconnect.')
            other = next(iter(room.members.values()), None)
            member = Member(secrets.token_urlsafe(16), clock())
            if other:
                enqueue(other, {'type': 'peer_joined', 'peer': member.id})
            room.members[role] = member
            return {'connection': member.id, 'role': role, 'peer': other.id if other else None,
                    'ice_servers': ice_servers, 'relay_configured': relay,
                    'invite_token': room.invite if role == 'host' else None,
                    'language': language.capabilities() if language else None,
                    'expires_in_s': max(0, int(room.expires - clock()))}

    @app.get('/call-api/rooms/{room_id}/events')
    async def events(room_id: str, request: Request):
        _, _, member = authorize(room_id, request)
        if member.polling:
            raise HTTPException(409, 'Only one event poll per session')
        member.polling = True
        try:
            try:
                first = await asyncio.wait_for(member.events.get(), timeout=20)
            except asyncio.TimeoutError:
                first = {'type': 'heartbeat'}
            result = [first]
            while not member.events.empty() and len(result) < 64:
                result.append(member.events.get_nowait())
            # The lease may have ended while waiting; never revive it implicitly.
            authorize(room_id, request)
            return {'events': result}
        finally:
            member.polling = False

    @app.post('/call-api/rooms/{room_id}/signal')
    async def signal(room_id: str, request: Request):
        room, role, member = authorize(room_id, request)
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 65536:
                raise HTTPException(413, 'Signaling payload exceeds limit')
        try:
            data = json.loads(raw)
            kind = data['type']
            if kind in ('offer', 'answer'):
                if (set(data) != {'type', 'sdp'} or not isinstance(data['sdp'], str)
                        or not 0 < len(data['sdp']) <= 49152
                        or role != ('host' if kind == 'offer' else 'guest')):
                    raise ValueError()
            elif kind == 'candidate':
                c = data['candidate']
                if (set(data) != {'type', 'candidate'} or not isinstance(c, dict)
                        or set(c) - {'candidate', 'sdpMid', 'sdpMLineIndex', 'usernameFragment'}
                        or not isinstance(c.get('candidate'), str) or len(c['candidate']) > 4096
                        or (c.get('sdpMid') is not None and (not isinstance(c['sdpMid'], str) or len(c['sdpMid']) > 256))
                        or (c.get('sdpMLineIndex') is not None and (type(c['sdpMLineIndex']) is not int or not 0 <= c['sdpMLineIndex'] <= 255))
                        or (c.get('usernameFragment') is not None and (not isinstance(c['usernameFragment'], str) or len(c['usernameFragment']) > 256))):
                    raise ValueError()
            else:
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            raise HTTPException(422, 'Unsupported signaling message') from None
        async with guard:
            room, role, member = authorize(room_id, request)
            other = next((v for r, v in room.members.items() if r != role), None)
            if not other:
                raise HTTPException(409, 'Partner is no longer connected')
            member.signals += 1
            if member.signals > 1024:
                raise HTTPException(429, 'Signaling limit reached; start a new call')
            enqueue(other, {'type': 'signal', 'peer': member.id, 'signal': data})
        return {'accepted': True}

    @app.post('/call-api/rooms/{room_id}/leave')
    async def leave(room_id: str, request: Request):
        async with guard:
            room, role, member = authorize(room_id, request)
            del room.members[role]
            for other in room.members.values():
                if not other.events.full():
                    enqueue(other, {'type': 'peer_left', 'peer': member.id})
            return {'left': True}

    @app.post('/call-api/rooms/{room_id}/recognize-preview')
    async def recognize_preview(room_id: str, request: Request):
        _, _, member = authorize(room_id, request)
        if language is None or not language.capabilities()['sign_to_text']['available']:
            raise HTTPException(503, 'Experimental sign model is unavailable')
        if request.headers.get('x-neosignis-experimental') != 'acknowledged':
            raise HTTPException(400, 'Acknowledge the unverified experimental preview first')
        if app.state.language_busy or member.previews >= 30:
            raise HTTPException(429, 'Sign preview is busy or the session limit was reached')
        mime = request.headers.get('content-type', '').split(';')[0]
        if mime not in ('video/webm', 'video/mp4'):
            raise HTTPException(415, 'Video-only WebM or MP4 required')
        payload = bytearray()
        async for chunk in request.stream():
            payload.extend(chunk)
            if len(payload) > 8 * 1024**2:
                raise HTTPException(413, 'Sign clip exceeds 8 MiB')
        if not payload:
            raise HTTPException(422, 'Empty sign clip')
        authorize(room_id, request)
        if app.state.language_busy or member.previews >= 30:
            raise HTTPException(429, 'Another sign is still processing')
        app.state.language_busy = True
        member.previews += 1
        operation = asyncio.create_task(asyncio.to_thread(language.preview, bytes(payload), mime))
        app.state.language_operations.add(operation)
        def finished(task):
            app.state.language_operations.discard(task)
            payload.clear()
            app.state.language_busy = False
            if not task.cancelled():
                task.exception()  # Observe failures even if the HTTP caller disconnected.
        operation.add_done_callback(finished)
        try:
            from .experiment import ExperimentResult
            result = await asyncio.shield(operation)
            result = ExperimentResult.model_validate(result).model_dump(mode='json')
            labels = language.capabilities()['sign_to_text'].get('labels', ())
            if result['candidate_text'] not in {None, *labels, *(label.capitalize() + '.' for label in labels if len(label) > 1)}:
                raise ValueError('Unsupported sign result')
            authorize(room_id, request)
            return result | {'demo_preview': True,
                             'validation_correct': language.capabilities()['sign_to_text']['validation_correct'],
                             'validation_examples': language.capabilities()['sign_to_text']['validation_examples']}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(422, 'This clip could not be checked; try one complete supported sign') from None

    @app.post('/call-api/rooms/{room_id}/render-reference')
    async def render_reference(room_id: str, request: Request):
        authorize(room_id, request)
        if language is None:
            raise HTTPException(503, 'Sign references are unavailable')
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 1024:
                raise HTTPException(413, 'Reference request too large')
        try:
            data = json.loads(body)
            if set(data) != {'text'}:
                raise ValueError()
            return language.render(data['text'])
        except (ValueError, KeyError, TypeError):
            raise HTTPException(422, 'No approved ASL playback matches this message. You can still send it as text.') from None

    @app.get('/call-api/rooms/{room_id}/reference/{asset_id}')
    async def reference(room_id: str, asset_id: str, request: Request):
        authorize(room_id, request)
        try:
            path = language.media(asset_id) if language else None
            if not path:
                raise ValueError()
        except (OSError, ValueError):
            raise HTTPException(404, 'Reference unavailable') from None
        return FileResponse(path, media_type='video/mp4')

    if static_dir:
        app.mount('/', StaticFiles(directory=static_dir, html=True), name='call_ui')
    return app


def environment_language():
    if os.getenv('NEOSIGNIS_CALL_LANGUAGE_ENABLED', '1') != '1':
        return None
    from .proprietary_call_language import ProprietaryCallLanguage
    root = Path(__file__).resolve().parents[2]
    return ProprietaryCallLanguage(
        os.getenv('NEOSIGNIS_ALPHABET_MODEL_ROOT', str(root / 'data/local/models/alphabet-baseline-2026-12-15')),
        os.getenv('NEOSIGNIS_ASL_PLAYBACK_ROOT'),
    )


app = create_app(static_dir=os.getenv('NEOSIGNIS_CALL_STATIC_DIR'), language=environment_language())
