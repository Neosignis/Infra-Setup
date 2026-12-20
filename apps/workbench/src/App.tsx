import { useEffect, useState } from 'react';
import ContributorStudio from './ContributorStudio';
import { ThemeProvider } from './Theme';
import CallRoom from './CallRoom';

const inStudio = () => import.meta.env.VITE_CALL_ONLY !== '1' && window.location.hash.startsWith('#studio');

export default function App() {
  const [studio, setStudio] = useState(inStudio);
  const [visitedStudio, setVisitedStudio] = useState(inStudio);
  useEffect(() => {
    const change = () => {
      const next = inStudio();
      setStudio(next);
      if (next) setVisitedStudio(true);
    };
    window.addEventListener('hashchange', change);
    return () => window.removeEventListener('hashchange', change);
  }, []);
  return <ThemeProvider>
    {!studio && <CallRoom workbench={import.meta.env.VITE_CALL_ONLY !== '1'} />}
    {visitedStudio && <div hidden={!studio} style={{ display: studio ? undefined : 'none' }}><ContributorStudio active={studio} /></div>}
  </ThemeProvider>;
}
