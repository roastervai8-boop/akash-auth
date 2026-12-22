"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

export type Theme = "dark" | "light";

const STORAGE_KEY = "akash_theme";

interface ThemeContextValue {
  theme: Theme;
  setTheme: (theme: Theme) => void;
  toggleTheme: () => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

/**
 * Read the saved theme.
 *
 * localStorage is the source of truth; the `<html data-theme>` attribute is a
 * fallback for the case where storage is blocked. The inline script in
 * `<head>` applies the attribute before the browser paints, so reading it
 * here never causes a visible flash.
 */
function readStoredTheme(): Theme {
  if (typeof window === "undefined") return "dark";
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored === "light" || stored === "dark") return stored;
  } catch {
    // storage blocked — fall through to the DOM attribute
  }
  const attr = document.documentElement.getAttribute("data-theme");
  return attr === "light" ? "light" : "dark";
}

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  // The server always renders "dark", so the first client render must match it
  // or React reports a hydration mismatch. The real theme is picked up in the
  // mount effect below — the inline boot script has already painted the page
  // in the correct colours by then, so there is no visible flash.
  const [theme, setThemeState] = useState<Theme>("dark");
  const [ready, setReady] = useState(false);

  // Adopt the saved theme once we are on the client.
  useEffect(() => {
    setThemeState(readStoredTheme());
    setReady(true);
  }, []);

  // Keep the <html> attribute and color-scheme in sync (also across tabs).
  useEffect(() => {
    if (!ready) return;
    document.documentElement.setAttribute("data-theme", theme);
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // storage can be blocked in private mode — the theme still applies.
    }
  }, [theme, ready]);

  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key !== STORAGE_KEY) return;
      if (event.newValue === "light" || event.newValue === "dark") {
        setThemeState(event.newValue);
      }
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  const setTheme = useCallback((next: Theme) => setThemeState(next), []);
  const toggleTheme = useCallback(
    () => setThemeState((current) => (current === "dark" ? "light" : "dark")),
    [],
  );

  const value = useMemo<ThemeContextValue>(
    () => ({ theme, setTheme, toggleTheme }),
    [theme, setTheme, toggleTheme],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

/**
 * Theme state. Safe to call outside the provider (falls back to a local
 * state) so isolated components such as the toggle never crash.
 */
export function useTheme(): ThemeContextValue {
  const context = useContext(ThemeContext);
  const [fallback, setFallback] = useState<Theme>("dark");

  // Adopt the saved theme on the client, same as the provider does.
  useEffect(() => {
    setFallback(readStoredTheme());
  }, []);

  const setFallbackTheme = useCallback((next: Theme) => {
    setFallback(next);
    document.documentElement.setAttribute("data-theme", next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // ignore
    }
  }, []);

  const fallbackValue = useMemo<ThemeContextValue>(
    () => ({
      theme: fallback,
      setTheme: setFallbackTheme,
      toggleTheme: () => setFallbackTheme(fallback === "dark" ? "light" : "dark"),
    }),
    [fallback, setFallbackTheme],
  );

  return context ?? fallbackValue;
}
