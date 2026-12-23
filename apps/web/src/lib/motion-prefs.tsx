"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export type MotionPref = "system" | "on" | "off";
const STORAGE_KEY = "jarvis-reduced-motion";

type Ctx = { pref: MotionPref; setPref: (p: MotionPref) => void; reduced: boolean };
const MotionContext = createContext<Ctx | null>(null);

function systemPrefersReduced(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

/** "on" forces reduced motion, "off" forces full motion, "system" follows the OS setting. */
export function MotionProvider({ children }: { children: ReactNode }) {
  const [pref, setPrefState] = useState<MotionPref>("system");
  const [system, setSystem] = useState(false);

  useEffect(() => {
    const stored = localStorage.getItem(STORAGE_KEY);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate from storage after mount
    if (stored === "on" || stored === "off" || stored === "system") setPrefState(stored);
    const mq = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    setSystem(systemPrefersReduced());
    const onChange = () => setSystem(systemPrefersReduced());
    mq?.addEventListener?.("change", onChange);
    return () => mq?.removeEventListener?.("change", onChange);
  }, []);

  const reduced = pref === "on" || (pref === "system" && system);

  useEffect(() => {
    document.documentElement.classList.toggle("reduce-motion", reduced);
  }, [reduced]);

  const setPref = (p: MotionPref) => {
    setPrefState(p);
    localStorage.setItem(STORAGE_KEY, p);
  };

  return <MotionContext.Provider value={{ pref, setPref, reduced }}>{children}</MotionContext.Provider>;
}

export function useMotionPrefs(): Ctx {
  const ctx = useContext(MotionContext);
  if (!ctx) throw new Error("useMotionPrefs must be used inside <MotionProvider>");
  return ctx;
}

/** Safe outside the provider too (falls back to the OS setting). */
export function useReducedMotion(): boolean {
  const ctx = useContext(MotionContext);
  return ctx ? ctx.reduced : systemPrefersReduced();
}
