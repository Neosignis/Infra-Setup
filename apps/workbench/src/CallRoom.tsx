import { useEffect, useRef, useState } from 'react';
import BrandMark from './BrandMark';
import { ThemeToggle } from './Theme';
import CallLanguagePanel, { ReferencePlayer } from './CallLanguagePanel';
import type { LanguageCapabilities } from './call-language';
import { PeerCall, createCall, credentialsFromHash, invitation, type CallCredentials, type CallState, type ConversationLine } from './call-client';

export default function CallRoom({ workbench = true }: { workbench?: boolean }) {
  const [credentials, setCredentials] = useState(() => credentialsFromHash(window.location.hash));
  const [state, setState] = useState<CallState>('ended'), [busy, setBusy] = useState(false);
  const [error, setError] = useState(''), [invite, setInvite] = useState(''), [copied, setCopied] = useState(false);
  const [local, setLocal] = useState<MediaStream | null>(null), [remote, setRemote] = useState<MediaStream | null>(null);
  const [mic, setMic] = useState(true), [camera, setCamera] = useState(true), [withMic, setWithMic] = useState(true);
  const [relay, setRelay] = useState(false), [text, setText] = useState(''), [lines, setLines] = useState<ConversationLine[]>([]);
  const [playNeeded, setPlayNeeded] = useState(false);
  const [language, setLanguage] = useState<LanguageCapabilities | null>(null), [sendingSign, setSendingSign] = useState(false);
  const localVideo = useRef<HTMLVideoElement>(null), remoteVideo = useRef<HTMLVideoElement>(null);
  const client = useRef<PeerCall | null>(null), generation = useRef(0), messages = useRef<HTMLDivElement>(null);

  useEffect(() => () => { generation.current++; client.current?.close(); }, []);
  useEffect(() => {
    const previous = document.title; document.title = 'Neosignis · Video call';
    return () => { document.title = previous; };
  }, []);
  useEffect(() => { if (localVideo.current) localVideo.current.srcObject = local; }, [local]);
  useEffect(() => {
    const video = remoteVideo.current;
    if (video) { video.srcObject = remote; if (remote) void video.play().catch(() => setPlayNeeded(true)); }
    if (!remote) setPlayNeeded(false);
  }, [remote]);
  useEffect(() => { if (messages.current) messages.current.scrollTop = messages.current.scrollHeight; }, [lines]);
  useEffect(() => {
    const end = () => client.current?.close();
    window.addEventListener('pagehide', end);
    return () => window.removeEventListener('pagehide', end);
  }, []);

  async function join(makeNew: boolean) {
    const attempt = ++generation.current; setBusy(true); setError(''); setLines([]); setLanguage(null); setSendingSign(false);
    let media: MediaStream | null = null;
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error('Camera access needs HTTPS or localhost. Open the shared HTTPS link.');
      media = await navigator.mediaDevices.getUserMedia({ audio: withMic ? { echoCancellation: true, noiseSuppression: true } : false,
        video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 24, max: 30 }, facingMode: 'user' } });
      if (attempt !== generation.current) { media.getTracks().forEach(t => t.stop()); return; }
      let next: CallCredentials | null = credentials;
      if (makeNew) {
        const created = await createCall(); next = { room: created.room, token: created.token };
        if (attempt !== generation.current) { media.getTracks().forEach(t => t.stop()); return; }
        setInvite(invitation(created.room, created.invite_token));
        setCredentials(next); history.replaceState(null, '', `#call/${next.room}~${next.token}`);
      }
      if (!next) throw new Error('Create a call or open an invitation link.');
      const call = new PeerCall(next, { state: value => { if (attempt === generation.current) setState(value); },
        remote: stream => { if (attempt === generation.current) setRemote(stream); },
        line: line => { if (attempt === generation.current) setLines(old => [...old.slice(-199), line]); },
        error: message => { if (attempt === generation.current) { setError(message); setLocal(null); } } });
      client.current = call; setLocal(media); setMic(withMic); setCamera(true); setState('connecting');
      const joined = await call.connect(media);
      if (attempt === generation.current) {
        setRelay(joined.relay_configured);
        setLanguage(joined.language || null);
        if (joined.invite_token) setInvite(invitation(next.room, joined.invite_token));
      }
    } catch (cause) {
      media?.getTracks().forEach(track => track.stop()); client.current?.close();
      if (attempt === generation.current) { setLocal(null); setState('failed'); setError(cause instanceof Error ? cause.message : 'Could not join. Check camera permission and try again.'); }
    } finally { if (attempt === generation.current) setBusy(false); }
  }

  async function leave() {
    generation.current++; const leaving = client.current?.close(); client.current = null;
    local?.getTracks().forEach(track => track.stop()); setLocal(null); setRemote(null); setLanguage(null); setLines([]); setBusy(true); setState('ended');
    await leaving; setBusy(false);
  }
  async function sendAsSign() {
    const call = client.current, attempt = generation.current;
    if (!call) return;
    setSendingSign(true); setError('');
    try { await call.sendReference(text); if (generation.current === attempt) setText(''); }
    catch (cause) { if (generation.current === attempt) setError(cause instanceof Error ? cause.message : 'Sign reference could not be sent.'); }
    finally { if (generation.current === attempt) setSendingSign(false); }
  }
  const inCall = !!local && state !== 'failed';
  const stateLabel = { waiting: 'Waiting for your partner', connecting: 'Connecting your call…', connected: 'Connected', failed: 'Connection needs attention', ended: 'Ready when you are' }[state];

  return <div className="call-shell">
    <a className="skip-link" href="#call-main">Skip to call</a>
    <header className="call-header"><a className="brand" href="#call"><span className="brand-mark"><BrandMark /></span><span>Neosignis<span className="brand-subtitle">LIVE CONVERSATION</span></span></a><div className="topbar-actions">{workbench && <a href="#interpreter">Interpreter workbench</a>}<ThemeToggle /></div></header>
    <main id="call-main" className="call-main">
      <div className="call-heading"><div><span className="eyebrow">A LITTLE CLOSER, WHEREVER YOU ARE</span><h1>Make room for <span className="text-accent">conversation.</span></h1><p>Two people. One private call. Camera, audio and text, together.</p></div><span className="state-pill" role="status">{stateLabel}</span></div>
      {error && <div className="call-error" role="alert">{error}</div>}
      {!inCall && <section className="panel call-entry" aria-label="Join a conversation"><div><h2>{credentials ? 'Your conversation is waiting.' : 'Start with a shared link.'}</h2><p>{credentials ? 'Join with your camera. Your partner will see you when the call connects.' : 'Create a call, then send the invitation to one person. Links expire after one hour.'}</p><label className="call-mic-choice"><input type="checkbox" checked={withMic} onChange={event => setWithMic(event.target.checked)} disabled={busy} /> Use microphone</label></div><button className="button primary" disabled={busy} onClick={() => void join(!credentials)}>{busy ? 'Please wait…' : credentials ? 'Join call' : 'Create a call'}</button>{busy && <button className="button" onClick={() => void leave()}>Cancel</button>}</section>}
      {!inCall && credentials && !busy && <p><button className="text-button" onClick={() => { setCredentials(null); setInvite(''); setError(''); history.replaceState(null, '', '#call'); }}>Start a new call instead</button></p>}
      <div className="call-workspace">
        <section className="call-video-area" aria-label="Call video">
          <div className="call-remote"><video ref={remoteVideo} autoPlay playsInline aria-label="Partner video" />{!remote && <div className="call-video-empty"><span className="call-orbit" aria-hidden="true">↔</span><h2>{inCall ? 'Your partner will appear here.' : 'A space to be seen.'}</h2><p>Keep your face, upper body and signing hands in view.</p></div>}<span className="call-video-label">Your partner</span></div>
          <div className="call-self"><video ref={localVideo} autoPlay playsInline muted aria-label="Your camera" /><span className="call-video-label">You {inCall && !camera ? '· Camera off' : ''}</span></div>
          {playNeeded && <button className="button" onClick={() => { void remoteVideo.current?.play().then(() => setPlayNeeded(false)); }}>Play partner audio/video</button>}
          {inCall && <div className="call-controls"><button className="button" aria-pressed={!mic} disabled={!local.getAudioTracks().length} onClick={() => { local.getAudioTracks().forEach(t => t.enabled = !mic); setMic(!mic); }}>{mic ? 'Mute microphone' : 'Unmute microphone'}</button><button className="button" aria-pressed={!camera} onClick={() => { local.getVideoTracks().forEach(t => t.enabled = !camera); setCamera(!camera); }}>{camera ? 'Turn camera off' : 'Turn camera on'}</button><button className="button call-leave" onClick={leave}>Leave call</button></div>}
        </section>
        <aside className="panel call-conversation" aria-label="Shared conversation"><div className="panel-heading"><h2>Conversation</h2><span className="eyebrow">TEXT & ASL</span></div><div className="call-messages" ref={messages} role="log" aria-live="polite" aria-label="Conversation messages">{!lines.length && <div className="call-text-empty"><h3>Another way to connect.</h3><p>Messages appear for both people after the call connects.</p></div>}{lines.map(line => <div className={`call-message ${line.sender}`} key={line.id}><span>{line.sender === 'you' ? 'You' : 'Partner'} · {line.kind === 'sign_candidate' ? 'Unverified sign suggestion' : line.kind === 'sign_reference' ? 'ASL reference' : 'Typed message'}</span><p>{line.text}</p>{line.reference && client.current && <ReferencePlayer call={client.current} reference={line.reference} />}</div>)}</div><form className="call-compose" onSubmit={event => { event.preventDefault(); try { client.current?.send(text); setText(''); setError(''); } catch (cause) { setError(cause instanceof Error ? cause.message : 'Message could not be sent.'); } }}><label htmlFor="call-message">Message your partner</label><textarea id="call-message" maxLength={2000} value={text} onChange={event => setText(event.target.value)} disabled={state !== 'connected'} placeholder="Type a message…" rows={3} /><div className="call-compose-actions"><button className="button primary" disabled={state !== 'connected' || !text.trim()}>Send message</button>{language?.text_to_sign.available && <button className="button" type="button" onClick={() => void sendAsSign()} disabled={state !== 'connected' || !text.trim() || sendingSign}>{sendingSign ? 'Sending ASL…' : 'Send as ASL'}</button>}</div>{language?.text_to_sign.available && <p>ASL reference playback: type hello, yes or no as one complete message. Sentences are not supported.</p>}</form></aside>
      </div>
      {inCall && local && language && client.current && <CallLanguagePanel key={credentials?.room} call={client.current} language={language} stream={local} camera={camera} connected={state === 'connected'} />}
      {invite && inCall && <section className="panel call-invite"><div><h2>Invite one person</h2><p>Anyone with this link can take the guest seat. Share it privately.</p><input aria-label="Invitation link" readOnly value={invite} /></div><button className="button" onClick={() => void navigator.clipboard.writeText(invite).then(() => setCopied(true)).catch(() => setError('Copy the invitation from the link field.'))}>{copied ? 'Link copied' : 'Copy invite link'}</button></section>}
      <p className="call-footnote">Call media and shared messages travel between browsers. Opt-in sign checks send a short video-only clip to the host Mac for processing in memory; captured clips and chat history are not saved by the call service. ASL reference videos load from the host. {inCall && !relay ? 'Direct connection mode; some networks need a TURN relay.' : ''}</p>
      <div className="call-scope-note"><strong>Experimental three-sign demo.</strong> Hello, yes and no only. Sign recognition is unverified; text-to-sign uses attributed dataset reference videos. Continuous signing, sentence translation and a production signing avatar are not available.{!language && ' Join a language-enabled call to use the sign controls.'}</div>
    </main>
  </div>;
}
