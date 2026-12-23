"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

export type ThemePref = "dark" | "light" | "system";
export type Theme = "dark" | "light";
const STORAGE_KEY = "jarvis-theme";

/** Runs before hydration (inlined in <head>) so the page never flashes the wrong theme. */
export const themeBootScript = `(function(){try{var p=localStorage.getItem("${STORAGE_KEY}");var t=p==="light"?"light":p==="system"?(matchMedia("(prefers-color-scheme: light)").matches?"light":"dark"):"dark";var c=document.documentElement.classList;c.remove("light","dark");c.add(t);var m=localStorage.getItem("jarvis-reduced-motion");if(m==="on"||(m!=="off"&&matchMedia("(prefers-reduced-motion: reduce)").matches))c.add("reduce-motion");}catch(e){}})();`;

type ThemeContextValue = {
  pref: ThemePref;
  theme: Theme;
  setPref: (p: ThemePref) => void;
  toggle: () => void;
};
const ThemeContext = createContext<ThemeContextValue | null>(null);

function resolve(pref: ThemePref): Theme {
  if (pref !== "system") return pref;
  return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

function apply(theme: Theme) {
  const cl = document.documentElement.classList;
  cl.remove("light", "dark");
  cl.add(theme);
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [pref, setPrefState] = useState<ThemePref>("dark");
  const [theme, setTheme] = useState<Theme>("dark");

  useEffect(() => {
    const stored = localStorage.getItem(STORAGE_KEY);
    const p: ThemePref = stored === "light" || stored === "system" ? stored : "dark";
    // eslint-disable-next-line react-hooks/set-state-in-effect -- sync React with the theme the boot script applied
    setPrefState(p);
    setTheme(resolve(p));
  }, []);

  useEffect(() => {
    if (pref !== "system") return;
    const mq = window.matchMedia?.("(prefers-color-scheme: light)");
    const onChange = () => {
      const t = resolve("system");
      setTheme(t);
      apply(t);
    };
    mq?.addEventListener?.("change", onChange);
    return () => mq?.removeEventListener?.("change", onChange);
  }, [pref]);

  const setPref = useCallback((p: ThemePref) => {
    setPrefState(p);
    localStorage.setItem(STORAGE_KEY, p);
    const t = resolve(p);
    setTheme(t);
    apply(t);
  }, []);

  const toggle = useCallback(() => setPref(theme === "dark" ? "light" : "dark"), [theme, setPref]);

  return <ThemeContext.Provider value={{ pref, theme, setPref, toggle }}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useTheme must be used inside <ThemeProvider>");
  return ctx;
}
