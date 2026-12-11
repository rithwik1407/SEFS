import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

export type Theme = "day" | "night";

type Ctx = { theme: Theme; toggle: (origin?: { x: number; y: number }) => void };
const ThemeContext = createContext<Ctx>({ theme: "night", toggle: () => {} });

function initialTheme(): Theme {
  try {
    const saved = localStorage.getItem("sefs-theme");
    if (saved === "day" || saved === "night") return saved;
  } catch {
    /* storage unavailable */
  }
  return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "day" : "night";
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(initialTheme);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("sefs-theme", theme);
    } catch {
      /* ignore */
    }
  }, [theme]);

  // Switch with a circular reveal that grows from the toggle button.
  const toggle = useCallback((origin?: { x: number; y: number }) => {
    const next: Theme = theme === "night" ? "day" : "night";
    const doc = document as Document & { startViewTransition?: (cb: () => void) => unknown };
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (!doc.startViewTransition || reduce) {
      setTheme(next);
      return;
    }
    const x = origin?.x ?? window.innerWidth / 2;
    const y = origin?.y ?? 0;
    const r = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
    document.documentElement.style.setProperty("--vt-x", `${x}px`);
    document.documentElement.style.setProperty("--vt-y", `${y}px`);
    document.documentElement.style.setProperty("--vt-r", `${r}px`);
    doc.startViewTransition(() => {
      document.documentElement.dataset.theme = next;
      setTheme(next);
    });
  }, [theme]);

  return <ThemeContext.Provider value={{ theme, toggle }}>{children}</ThemeContext.Provider>;
}

export const useTheme = () => useContext(ThemeContext);
