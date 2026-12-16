import { checkedPreview, referenceFromMessage, supportedCandidates, type LanguageCapabilities, type SignPreview, type SignReference } from './call-language';
export type CallCredentials = { room: string; token: string };
export type CallState = 'waiting' | 'connecting' | 'connected' | 'failed' | 'ended';
export type ConversationLine = { id: string; text: string; sender: 'you' | 'partner'; kind?: 'text' | 'sign_candidate' | 'sign_reference'; reference?: SignReference };
type Join = { connection: string; role: 'host' | 'guest'; peer: string | null; ice_servers: RTCIceServer[]; relay_configured: boolean; invite_token: string | null; language?: LanguageCapabilities | null };
type Signal = { type: 'offer' | 'answer'; sdp: string } | { type: 'candidate'; candidate: RTCIceCandidateInit };
type Event = { type: 'heartbeat' | 'peer_joined' | 'peer_left' | 'signal'; peer?: string; signal?: Signal };

export function credentialsFromHash(hash: string): CallCredentials | null {
  const match = /^#call\/([A-Za-z0-9_-]{22})~([A-Za-z0-9_-]{43})$/.exec(hash);
  return match ? { room: match[1], token: match[2] } : null;
}

export function invitation(room: string, token: string) {
  return `${window.location.origin}${window.location.pathname}#call/${room}~${token}`;
}

export async function createCall(): Promise<{ room: string; token: string; invite_token: string }> {
  const response = await fetch('/call-api/rooms', { method: 'POST', headers: { 'X-Neosignis-Call': '1' } });
  if (!response.ok) throw new Error('The call service could not create a room. Please try again.');
  return response.json();
}

export class PeerCall {
  private connection = '';
  private role: 'host' | 'guest' = 'guest';
  private peer: string | null = null;
  private pc: RTCPeerConnection | null = null;
  private channel: RTCDataChannel | null = null;
  private ice: RTCIceCandidateInit[] = [];
  private servers: RTCIceServer[] = [];
  private stream: MediaStream | null = null;
  private abort = new AbortController();
  private stopped = false;
  private seen = new Set<string>();
  private offerStarted = false;
  private language: LanguageCapabilities | null = null;
  private media = new Map<string, Promise<string>>();

  constructor(private credentials: CallCredentials, private callbacks: {
    state: (state: CallState) => void;
    remote: (stream: MediaStream | null) => void;
    line: (line: ConversationLine) => void;
    error: (message: string) => void;
  }) {}

  private async request(path: string, body?: unknown, signal = this.abort.signal) {
    const response = await fetch(`/call-api/rooms/${this.credentials.room}/${path}`, {
      method: body === undefined ? 'GET' : 'POST', signal,
      headers: { 'X-Neosignis-Call': '1', Authorization: `Bearer ${this.credentials.token}`,
        'X-Call-Connection': this.connection, ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(typeof error.detail === 'string' ? error.detail : 'Call connection interrupted. Leave and join again.');
    }
    return response.json();
  }

  async connect(stream: MediaStream): Promise<Join> {
    this.stream = stream;
    const joined: Join = await this.request('join', {});
    this.connection = joined.connection;
    if (this.stopped) { this.leave(); throw new Error('Call cancelled'); }
    this.role = joined.role; this.peer = joined.peer; this.servers = joined.ice_servers;
    this.language = joined.language || null;
    this.resetPeer();
    this.callbacks.state(this.peer ? 'connecting' : 'waiting');
    void this.poll();
    if (this.role === 'host' && this.peer) await this.offer();
    return joined;
  }

  private resetPeer() {
    this.channel?.close(); this.channel = null;
    this.pc?.close();
    this.ice = []; this.offerStarted = false;
    this.callbacks.remote(null);
    const pc = this.pc = new RTCPeerConnection({ iceServers: this.servers });
    this.stream?.getTracks().forEach(track => pc.addTrack(track, this.stream!));
    const remote = new MediaStream();
    pc.ontrack = event => {
      if (this.stopped || this.pc !== pc) return;
      if (!remote.getTracks().some(t => t.id === event.track.id)) remote.addTrack(event.track);
      this.callbacks.remote(remote);
    };
    pc.onicecandidate = event => {
      if (event.candidate && this.peer && this.pc === pc && !this.stopped)
        void this.request('signal', { type: 'candidate', candidate: event.candidate.toJSON() }).catch(() => {});
    };
    pc.onconnectionstatechange = () => {
      if (this.pc !== pc || this.stopped) return;
      if (pc.connectionState === 'failed') this.fail('The networks could not connect. Leave and rejoin; a TURN relay may be required.');
      else if (pc.connectionState === 'disconnected') this.callbacks.state('connecting');
      else if (pc.connectionState === 'connected' && this.channel?.readyState === 'open') this.callbacks.state('connected');
    };
    pc.ondatachannel = event => this.attachChannel(event.channel);
    if (this.role === 'host') this.attachChannel(pc.createDataChannel('conversation', { ordered: true }));
  }

  private attachChannel(channel: RTCDataChannel) {
    this.channel = channel;
    channel.onopen = () => { if (!this.stopped && this.channel === channel) this.callbacks.state('connected'); };
    channel.onmessage = event => {
      if (this.stopped || this.channel !== channel || typeof event.data !== 'string' || event.data.length > 4096) return;
      try {
        const data = JSON.parse(event.data);
        if (typeof data.id !== 'string' || !data.id || data.id.length > 64 || this.seen.has(data.id)) return;
        let line: ConversationLine;
        if (data.type === 'sign_reference') {
          const reference = referenceFromMessage(data, this.language);
          if (!reference) return;
          line = { id: data.id, text: reference.asset.text, reference, kind: 'sign_reference', sender: 'partner' };
        } else if (data.type === 'sign_candidate') {
          if (!supportedCandidates.includes(data.text) || data.quality_validated !== false || data.confidence !== null || data.sender_confirmed !== true) return;
          line = { id: data.id, text: data.text, kind: 'sign_candidate', sender: 'partner' };
        } else {
          if (data.type !== 'text' || typeof data.text !== 'string' || !data.text.trim() || data.text.length > 2000) return;
          line = { id: data.id, text: data.text, kind: 'text', sender: 'partner' };
        }
        this.seen.add(data.id); if (this.seen.size > 200) this.seen.delete(this.seen.values().next().value!);
        this.callbacks.line(line);
      } catch { /* Unsupported data never becomes a transcript entry. */ }
    };
    channel.onclose = () => {
      // A normal peer departure can close the channel before its signaling event
      // arrives. Keep this seat alive so the partner can rejoin.
      if (!this.stopped && this.channel === channel) this.callbacks.state('waiting');
    };
  }

  private async offer() {
    if (!this.pc || this.offerStarted || this.stopped) return;
    this.offerStarted = true;
    const pc = this.pc;
    await pc.setLocalDescription(await pc.createOffer());
    if (!this.stopped && this.pc === pc) await this.request('signal', { type: 'offer', sdp: pc.localDescription!.sdp });
  }

  private async receive(signal: Signal) {
    const pc = this.pc;
    if (!pc) return;
    if (signal.type === 'candidate') {
      if (pc.remoteDescription) await pc.addIceCandidate(signal.candidate);
      else this.ice.push(signal.candidate);
      return;
    }
    await pc.setRemoteDescription({ type: signal.type, sdp: signal.sdp });
    for (const candidate of this.ice.splice(0)) await pc.addIceCandidate(candidate);
    if (signal.type === 'offer') {
      await pc.setLocalDescription(await pc.createAnswer());
      await this.request('signal', { type: 'answer', sdp: pc.localDescription!.sdp });
    }
  }

  private async poll() {
    let failures = 0;
    while (!this.stopped) {
      try {
        const result: { events: Event[] } = await this.request('events');
        failures = 0;
        for (const event of result.events) {
          if (this.stopped) return;
          if (event.type === 'peer_joined' && event.peer && event.peer !== this.peer) {
            this.peer = event.peer; this.resetPeer(); this.callbacks.state('connecting');
            if (this.role === 'host') await this.offer();
          } else if (event.type === 'peer_left' && event.peer === this.peer) {
            this.peer = null; this.resetPeer(); this.callbacks.state('waiting');
          } else if (event.type === 'signal' && event.peer === this.peer && event.signal) await this.receive(event.signal);
        }
      } catch (error) {
        if (this.stopped) return;
        if (++failures >= 3) { this.fail(error instanceof Error ? error.message : 'Call connection lost. Please rejoin.'); return; }
        await new Promise(resolve => setTimeout(resolve, 1000));
      }
    }
  }

  send(text: string) {
    if (!text.trim() || text.length > 2000 || this.channel?.readyState !== 'open' || this.channel.bufferedAmount > 65536)
      throw new Error('Wait until your partner is connected before sending.');
    const id = crypto.randomUUID();
    this.channel.send(JSON.stringify({ type: 'text', id, text: text.trim() }));
    this.callbacks.line({ id, text: text.trim(), sender: 'you' });
  }

  private sendLanguage(data: object, line: Omit<ConversationLine, 'id' | 'sender'>) {
    if (this.stopped || this.channel?.readyState !== 'open' || this.channel.bufferedAmount > 65536)
      throw new Error('Wait until your partner is connected before sending.');
    const id = crypto.randomUUID();
    this.channel.send(JSON.stringify({ ...data, id }));
    this.callbacks.line({ ...line, id, sender: 'you' });
  }

  sendSignCandidate(candidate: string) {
    if (!supportedCandidates.includes(candidate)) throw new Error('Unsupported sign suggestion.');
    this.sendLanguage({ type: 'sign_candidate', text: candidate, quality_validated: false, confidence: null, sender_confirmed: true },
      { text: candidate, kind: 'sign_candidate' });
  }

  async sendReference(text: string) {
    const value = await this.request('render-reference', { text });
    const reference = referenceFromMessage({ catalog_version: value.catalog_version, asset_id: value.asset?.id }, this.language);
    if (!reference) throw new Error('This sign reference is unavailable.');
    this.sendLanguage({ type: 'sign_reference', catalog_version: reference.catalog_version, asset_id: reference.asset.id },
      { text: reference.asset.text, kind: 'sign_reference', reference });
  }

  async previewSign(blob: Blob): Promise<SignPreview> {
    if (this.stopped || !this.language?.sign_to_text.available || blob.size > this.language.sign_to_text.max_bytes)
      throw new Error('The sign preview is unavailable or this clip is too large.');
    const response = await fetch(`/call-api/rooms/${this.credentials.room}/recognize-preview`, {
      method: 'POST', signal: this.abort.signal, body: blob,
      headers: { 'X-Neosignis-Call': '1', Authorization: `Bearer ${this.credentials.token}`, 'X-Call-Connection': this.connection,
        'X-Neosignis-Experimental': 'acknowledged', 'Content-Type': blob.type },
    });
    const value = await response.json();
    if (!response.ok) throw new Error(value.detail || 'Sign preview failed.');
    return checkedPreview(value);
  }

  referenceMedia(reference: SignReference): Promise<string> {
    if (!referenceFromMessage({ catalog_version: reference.catalog_version, asset_id: reference.asset.id }, this.language))
      return Promise.reject(new Error('Unknown sign reference.'));
    if (!this.media.has(reference.asset.id)) {
      // Short authenticated ranges survive interrupted mobile/tunnel transfers
      // without putting room capabilities into a video URL or exposing folders.
      const pending = (async () => {
        const size = 256 * 1024;
        const range = async (start: number, end: number) => {
          const response = await fetch(`/call-api/rooms/${this.credentials.room}/reference/${encodeURIComponent(reference.asset.id)}`, {
            signal: this.abort.signal, headers: { 'X-Neosignis-Call': '1', Authorization: `Bearer ${this.credentials.token}`,
              'X-Call-Connection': this.connection, Range: `bytes=${start}-${end}` },
          });
          const match = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(response.headers.get('Content-Range') || '');
          if (response.status !== 206 || !match || Number(match[1]) !== start || Number(match[2]) !== Math.min(end, Number(match[3]) - 1)
              || Number(match[3]) > 16 * 1024 ** 2 || response.headers.get('Content-Type') !== 'video/mp4')
            throw new Error('Sign video could not load.');
          const blob = await response.blob();
          if (blob.size !== Number(match[2]) - start + 1 || this.stopped) throw new Error('Sign video transfer interrupted.');
          return { blob, total: Number(match[3]) };
        };
        const first = await range(0, size - 1), chunks = [first.blob];
        for (let start = first.blob.size; start < first.total; start += size * 4) {
          const parts = await Promise.all([0, 1, 2, 3].map(i => start + i * size).filter(offset => offset < first.total)
            .map(offset => range(offset, Math.min(offset + size - 1, first.total - 1))));
          if (parts.some(part => part.total !== first.total)) throw new Error('Sign video changed during transfer.');
          chunks.push(...parts.map(part => part.blob));
        }
        const blob = new Blob(chunks, { type: 'video/mp4' });
        if (this.stopped || blob.size !== first.total) throw new Error('Call ended or sign transfer incomplete.');
        return URL.createObjectURL(blob);
      })();
      this.media.set(reference.asset.id, pending);
      void pending.catch(() => this.media.delete(reference.asset.id));
    }
    return this.media.get(reference.asset.id)!;
  }

  private fail(message: string) {
    this.close(); this.callbacks.error(message); this.callbacks.state('failed');
  }

  private leave() {
    if (this.connection) return fetch(`/call-api/rooms/${this.credentials.room}/leave`, {
      method: 'POST', keepalive: true, headers: { 'X-Neosignis-Call': '1',
        Authorization: `Bearer ${this.credentials.token}`, 'X-Call-Connection': this.connection },
    }).catch(() => {});
    return Promise.resolve();
  }

  close() {
    if (this.stopped) return Promise.resolve();
    this.stopped = true; this.abort.abort(); const leaving = this.leave();
    this.channel?.close(); this.pc?.close(); this.stream?.getTracks().forEach(track => track.stop());
    for (const pending of this.media.values()) void pending.then(url => URL.revokeObjectURL(url)).catch(() => {});
    this.media.clear();
    this.callbacks.remote(null);
    return leaving;
  }
}
