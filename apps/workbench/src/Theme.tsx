import { createContext, useContext, useEffect, useLayoutEffect, useState, type ReactNode } from 'react';

export type Theme = 'light' | 'dark';
export const THEME_KEY = 'neosignis.theme';
const ThemeContext = createContext<{ theme: Theme; toggle: () => void } | null>(null);

export function initialTheme(): Theme {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === 'light' || saved === 'dark') return saved;
  } catch { /* Camera use must still work when browser storage is blocked. */ }
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
  document.documentElement.style.colorScheme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#090e1e' : '#f7f9fd');
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [chosen, setChosen] = useState(false);
  useLayoutEffect(() => { applyTheme(theme); }, [theme]);
  useEffect(() => {
    const media = window.matchMedia?.('(prefers-color-scheme: dark)');
    const change = (event: MediaQueryListEvent) => { if (!chosen) setTheme(event.matches ? 'dark' : 'light'); };
    // A saved preference takes priority over changes to the system appearance.
    let saved = false;
    try { saved = ['light', 'dark'].includes(localStorage.getItem(THEME_KEY) || ''); } catch { /* unavailable */ }
    if (!saved) media?.addEventListener('change', change);
    return () => { if (!saved) media?.removeEventListener('change', change); };
  }, [chosen]);
  const toggle = () => {
    const next = theme === 'dark' ? 'light' : 'dark';
    setTheme(next); setChosen(true);
    try { localStorage.setItem(THEME_KEY, next); } catch { /* Keep the in-memory preference. */ }
  };
  return <ThemeContext.Provider value={{ theme, toggle }}>{children}</ThemeContext.Provider>;
}

export function ThemeToggle() {
  const context = useContext(ThemeContext);
  if (!context) return null;
  const { theme, toggle } = context;
  const label = `Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`;
  return <button className="theme-toggle" type="button" onClick={toggle} aria-label={label} title={label}>
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {theme === 'dark' ? <><circle cx="12" cy="12" r="4" /><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5" /></>
        : <path d="M20.5 13A8.5 8.5 0 0 1 11 3.5 8.5 8.5 0 1 0 20.5 13Z" />}
    </svg>
  </button>;
}
