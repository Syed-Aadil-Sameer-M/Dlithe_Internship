import { useCallback, useEffect, useState } from 'react';

const STORAGE_KEY = 'store-research-theme-palette';

// localStorage can throw (private mode, blocked cookies), so access is guarded.
function readStoredTheme() {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    return value === 'light' || value === 'dark' ? value : null;
  } catch {
    return null;
  }
}

function saveTheme(theme) {
  try {
    window.localStorage.setItem(STORAGE_KEY, theme);
  } catch {
    // Storage unavailable: the theme still works for this visit.
  }
}

function getInitialTheme() {
  if (typeof window === 'undefined') return 'light';
  const stored = readStoredTheme();
  if (stored) return stored;
  return 'light'; // Default to Warm Cream (#FAF6ED) & Soft Ivory (#FFFDF8) theme
}

/** Light/dark theme stored as data-theme on <html>. */
export default function useTheme() {
  const [theme, setTheme] = useState(getInitialTheme);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  const toggleTheme = useCallback(() => {
    const next = theme === 'dark' ? 'light' : 'dark';
    saveTheme(next);
    setTheme(next);
  }, [theme]);

  return { theme, toggleTheme };
}
