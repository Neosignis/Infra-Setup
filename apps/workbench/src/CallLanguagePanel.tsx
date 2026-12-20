import { useEffect, useRef, useState } from 'react';
import { RecordingSession } from './recorder';
import type { PeerCall } from './call-client';
import type { LanguageCapabilities, SignPreview, SignReference } from './call-language';

export function ReferencePlayer({ call, reference }: { call: PeerCall; reference: SignReference }) {
  const [url, setUrl] = useState(''), [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    void call.referenceMedia(reference).then(value => { if (active) setUrl(value); })
      .catch(() => { if (active) setError('Reference video unavailable. Please retry in a new call.'); });
    return () => { active = false; };
  }, [call, reference]);
  return <div className="call-reference">
    {url ? <video src={url} aria-label={`ASL reference: ${reference.asset.label}`} controls autoPlay muted playsInline /> : <p>{error || 'Loading ASL reference…'}</p>}
  </div>;
}

export default function CallLanguagePanel({ call, language, stream, camera, connected }: {
  call: PeerCall; language: LanguageCapabilities; stream: MediaStream; camera: boolean; connected: boolean;
}) {
  const [ack, setAck] = useState(false), [phase, setPhase] = useState<'idle' | 'recording' | 'processing'>('idle');
  const [seconds, setSeconds] = useState(0), [result, setResult] = useState<SignPreview | null>(null), [error, setError] = useState('');
  const session = useRef<RecordingSession | null>(null), generation = useRef(0);
  useEffect(() => () => { generation.current++; session.current?.dispose(); }, [call]);
  useEffect(() => {
    if (!camera || !connected) { generation.current++; session.current?.dispose(); session.current = null; setPhase('idle'); setResult(null); }
  }, [camera, connected]);
  function record() {
    const attempt = ++generation.current;
    session.current?.dispose(); setResult(null); setError(''); setSeconds(0);
    try {
      const recorder = new RecordingSession(new MediaStream(stream.getVideoTracks()), blob => {
        if (attempt !== generation.current) return;
        setPhase('processing');
        void call.previewSign(blob).then(value => { if (attempt === generation.current) { setResult(value); setPhase('idle'); } })
          .catch(cause => { if (attempt === generation.current) { setError(cause instanceof Error ? cause.message : 'Sign check failed.'); setPhase('idle'); } });
      }, message => { if (attempt === generation.current) { setError(message); setPhase('idle'); } },
      ms => { if (attempt === generation.current) setSeconds(ms / 1000); },
      { maxDurationMs: language.sign_to_text.max_duration_ms, maxBytes: language.sign_to_text.max_bytes });
      session.current = recorder; recorder.start(); setPhase('recording');
    } catch (cause) { setPhase('idle'); setError(cause instanceof Error ? cause.message : 'Recording unavailable.'); }
  }
  return <section className="panel call-sign-check" aria-label="Sign to text">
    <div className="panel-heading"><h2>Sign → text</h2><span className="eyebrow">EXPERIMENTAL</span></div>
    <p>{language.sign_to_text.available ? "Sign one letter, then finish recording to check the suggested text." : "Sign recognition is unavailable in this call."}</p>
    {language.sign_to_text.available && <>
    <p className="call-model-warning">The letter model got {language.sign_to_text.validation_correct} of {language.sign_to_text.validation_examples} held-out recordings right. Check every suggestion before sharing.</p>
    <label className="call-mic-choice"><input type="checkbox" checked={ack} disabled={phase !== 'idle'} onChange={e => setAck(e.target.checked)} /> I understand this is unverified. Send my short, video-only clip to the host Mac for this check.</label>
    <div className="call-controls">
      {phase === 'recording' ? <button className="button primary" onClick={() => session.current?.stop()}>Finish sign ({seconds.toFixed(1)}s)</button>
        : <button className="button primary" disabled={!ack || !camera || !connected || !language.sign_to_text.available || phase !== 'idle'} onClick={record}>{phase === 'processing' ? 'Checking sign…' : 'Record a letter'}</button>}
    </div>
    </>}
    {error && <p role="alert">{error}</p>}
    {result && <div className="call-sign-result" aria-live="polite"><strong>{result.candidate_text ? `Unverified suggestion: ${result.candidate_text}` : 'No suggestion. Please repeat the sign with both hands in view.'}</strong>
      <p>Share the suggestion if it matches what you signed. You can type a correction in the conversation.</p>
      {result.candidate_text && <button className="button" disabled={!connected} onClick={() => { try { call.sendSignCandidate(result.candidate_text!); setResult(null); setError(''); } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not share.'); } }}>Share unverified suggestion</button>}
      <button className="text-button" onClick={() => setResult(null)}>Discard suggestion</button>
    </div>}
  </section>;
}
