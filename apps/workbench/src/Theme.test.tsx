import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { initialTheme, THEME_KEY, ThemeProvider, ThemeToggle } from './Theme';

let listeners: Set<(event: MediaQueryListEvent) => void>;
beforeEach(() => {
  localStorage.clear();
  listeners = new Set();
  vi.stubGlobal('matchMedia', vi.fn().mockReturnValue({
    matches: true,
    addEventListener: (_: string, listener: (event: MediaQueryListEvent) => void) => listeners.add(listener),
    removeEventListener: (_: string, listener: (event: MediaQueryListEvent) => void) => listeners.delete(listener),
  }));
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); localStorage.clear(); delete document.documentElement.dataset.theme; });

const controls = () => <ThemeProvider><ThemeToggle /></ThemeProvider>;
const systemAppearance = (matches: boolean) => act(() => {
  for (const listener of listeners) listener({ matches } as MediaQueryListEvent);
});

describe('workspace appearance', () => {
  it('uses system appearance without writing browser storage', () => {
    render(controls());
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(localStorage.length).toBe(0);
    systemAppearance(false);
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('remembers an explicit choice across a fresh mount', () => {
    const first = render(controls());
    fireEvent.click(screen.getByRole('button', { name: 'Switch to light mode' }));
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(localStorage.getItem(THEME_KEY)).toBe('light');
    expect(localStorage.length).toBe(1);
    first.unmount(); render(controls());
    expect(document.documentElement.dataset.theme).toBe('light');
    systemAppearance(true);
    expect(document.documentElement.dataset.theme).toBe('light');
    fireEvent.click(screen.getByRole('button', { name: 'Switch to dark mode' }));
    expect(localStorage.getItem(THEME_KEY)).toBe('dark');
  });

  it('ignores invalid stored values and uses the system preference', () => {
    localStorage.setItem(THEME_KEY, 'unexpected');
    expect(initialTheme()).toBe('dark');
  });

  it('keeps theme controls working when browser storage is denied', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new DOMException('Blocked'); });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('Blocked'); });
    render(controls());
    fireEvent.click(screen.getByRole('button', { name: 'Switch to light mode' }));
    expect(document.documentElement.dataset.theme).toBe('light');
    systemAppearance(true);
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(screen.getByRole('button', { name: 'Switch to dark mode' })).toBeEnabled();
  });

  it('updates browser chrome and removes system listeners on unmount', () => {
    const meta = document.createElement('meta'); meta.name = 'theme-color'; document.head.append(meta);
    const mounted = render(controls());
    expect(document.documentElement.style.colorScheme).toBe('dark');
    expect(meta.content).toBe('#090e1e');
    fireEvent.click(screen.getByRole('button', { name: 'Switch to light mode' }));
    expect(document.documentElement.style.colorScheme).toBe('light');
    expect(meta.content).toBe('#f7f9fd');
    mounted.unmount(); expect(listeners.size).toBe(0); meta.remove();
  });
});
