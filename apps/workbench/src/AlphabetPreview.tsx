import { useEffect, useState, type FormEvent } from 'react';
import { ThemeToggle } from './Theme';

type Evaluation = { correct: number; examples: number; split: string; excluded_letters: string[] };
const letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('');
const types: Record<string, string> = { mov: 'video/quicktime', mp4: 'video/mp4', webm: 'video/webm' };
const localHeader = { 'X-Neosignis-Request': '1' };

export default function AlphabetPreview() {
  const [evaluation, setEvaluation] = useState<Evaluation | null>(null);
  const [connection, setConnection] = useState('Checking the local model…');
  const [file, setFile] = useState<File | null>(null);
  const [expected, setExpected] = useState('');
  const [candidate, setCandidate] = useState('');
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    async function connect() {
      try {
        const response = await fetch('/research/alphabet/status', { headers: localHeader, signal: controller.signal });
        if (!response.ok) throw new Error('Local alphabet model is unavailable.');
        const status = await response.json();
        if (!status.available || !status.evaluation) throw new Error('Local alphabet model is unavailable.');
        setEvaluation(status.evaluation);
        setConnection('Local alphabet model connected');
      } catch {
        if (!controller.signal.aborted) setConnection('Local alphabet model is unavailable.');
      }
    }
    void connect();
    return () => controller.abort();
  }, []);

  async function classify(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || !evaluation || pending) return;
    const mime = types[file.name.split('.').pop()?.toLowerCase() ?? ''];
    if (!mime || !file.size || file.size > 16 * 1024 ** 2) {
      setError('Choose a nonempty MOV, MP4, or WebM file up to 16 MiB.');
      return;
    }
    setError('');
    setCandidate('');
    setPending(true);
    try {
      const response = await fetch('/research/alphabet', {
        method: 'POST', headers: { ...localHeader, 'Content-Type': mime }, body: file,
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'The local model could not check this clip.');
      if (result.quality_validated !== false || typeof result.candidate_letter !== 'string'
          || !letters.includes(result.candidate_letter)) throw new Error('The alphabet model returned an invalid result.');
      setCandidate(result.candidate_letter);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The local model could not check this clip.');
    } finally {
      setPending(false);
    }
  }

  return <div className="alphabet-shell">
    <header className="topbar"><a href="#interpreter">Back to Interpreter</a><ThemeToggle /></header>
    <main>
      <div className="page-heading"><div><h1>Test a signed letter</h1><p>Choose a short video of one ASL letter. The model makes an experimental guess from A to Z.</p></div></div>
      <div className="workbench-grid interpreter-grid">
        <form className="panel reply-panel" onSubmit={classify}>
          <h2>Choose a clip</h2>
          <label className="field-label" htmlFor="alphabet-file">Video file</label>
          <input id="alphabet-file" type="file" accept=".mov,.mp4,.webm,video/quicktime,video/mp4,video/webm" disabled={pending}
            onChange={event => { setFile(event.target.files?.[0] ?? null); setCandidate(''); setError(''); }} />
          <label className="field-label" htmlFor="alphabet-expected">Verified letter (optional)</label>
          <select id="alphabet-expected" value={expected} onChange={event => setExpected(event.target.value)}>
            <option value="">Choose a letter</option>
            {letters.map(letter => <option key={letter} value={letter}>{letter}</option>)}
          </select>
          <button className="button primary alphabet-submit" disabled={!file || !evaluation || pending}>{pending ? 'Checking…' : 'Check letter'}</button>
          <p className="field-help">MOV, MP4, or WebM, up to 16 MiB. Video frames are processed locally.</p>
          {error && <p className="feedback error" role="alert">{error}</p>}
        </form>
        <section className="panel interpretation-panel" aria-live="polite" aria-busy={pending}>
          <h2>Result</h2>
          <p>{connection}</p>
          {evaluation && <p className="field-help">Baseline: {evaluation.correct}/{evaluation.examples} correct on held-out {evaluation.split === 'take_holdout' ? 'takes' : 'clips'}.{evaluation.excluded_letters.length > 0 && ` No held-out result for ${evaluation.excluded_letters.join(', ')}.`}</p>}
          {candidate && <><span className="result-label">Unverified model guess</span><p className="interpreted-text">{candidate}</p>
            {expected && <p>Verified letter: {expected}. {candidate === expected ? 'Matches the verified letter.' : 'Differs from the verified letter.'}</p>}</>}
        </section>
      </div>
    </main>
  </div>;
}
