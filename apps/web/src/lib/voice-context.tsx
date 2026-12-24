"use client";

/**
 * App-wide voice state: which capture is using the microphone (for the privacy indicator), spoken-reply
 * playback, voice preferences and the optional wake-word listener.
 */
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { settings, type UserSettings } from "@/lib/api";
import { SpeechPlayer, WakeListener } from "@/lib/voice";

export type VoicePrefs = Pick<UserSettings, "speak_replies" | "voice_auto_send" | "wake_word_enabled">;
export type Capture = "record" | "wake";
export type WakeState = "off" | "starting" | "on" | "paused" | "error";

const DEFAULT_PREFS: VoicePrefs = { speak_replies: "voice", voice_auto_send: true, wake_word_enabled: false };

type VoiceContextValue = {
  prefs: VoicePrefs;
  /** The owner's saved preferences, loading (or retrying) them first if needed. Use before acting on them. */
  ensurePrefs: () => Promise<VoicePrefs>;
  setPrefs: (changes: Partial<VoicePrefs>) => void;
  captures: ReadonlySet<Capture>;
  setCapture: (c: Capture, on: boolean) => void;
  speaking: boolean;
  speak: (text: string) => Promise<void>;
  stopSpeaking: () => void;
  wake: { state: WakeState; message: string | null };
  /** Stop every microphone use now (recording and wake word) until turned back on. */
  muteAll: () => void;
  resumeWake: () => void;
  /** The chat screen registers here to receive "wake word heard". Returns an unsubscribe function. */
  onWake: (cb: () => void) => () => void;
  /** Mute requests reach the recorder through this. */
  onMute: (cb: () => void) => () => void;
};

const VoiceContext = createContext<VoiceContextValue | null>(null);

export function VoiceProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [prefs, setPrefsState] = useState<VoicePrefs>(DEFAULT_PREFS);
  const [captures, setCaptures] = useState<ReadonlySet<Capture>>(new Set());
  const [speaking, setSpeaking] = useState(false);
  const [wake, setWake] = useState<{ state: WakeState; message: string | null }>({ state: "off", message: null });
  const [paused, setPaused] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const playerRef = useRef<SpeechPlayer | null>(null);
  const wakeSubs = useRef(new Set<() => void>());
  const muteSubs = useRef(new Set<() => void>());
  const pendingWake = useRef(false);

  // Defaults apply only until the saved preferences arrive. Anything that acts on them (auto-send, reading
  // aloud) awaits ensurePrefs(), so a quick first tap, or a failed first load, never uses the defaults.
  const prefsRef = useRef<VoicePrefs>(DEFAULT_PREFS);
  const loadRef = useRef<Promise<void> | null>(null);
  const ensurePrefs = useCallback(async (): Promise<VoicePrefs> => {
    if (!loadRef.current) {
      loadRef.current = settings
        .get()
        .then((s) => {
          const loaded = {
            speak_replies: s.speak_replies,
            voice_auto_send: s.voice_auto_send,
            wake_word_enabled: s.wake_word_enabled,
          };
          prefsRef.current = loaded;
          setPrefsState(loaded);
        })
        .catch(() => {
          loadRef.current = null; // try again next time
        });
    }
    await loadRef.current;
    return prefsRef.current;
  }, []);

  useEffect(() => {
    void ensurePrefs();
  }, [ensurePrefs]);

  const setPrefs = useCallback((changes: Partial<VoicePrefs>) => {
    prefsRef.current = { ...prefsRef.current, ...changes };
    setPrefsState((p) => ({ ...p, ...changes }));
    if ("wake_word_enabled" in changes) {
      setPaused(false);
      setAttempt((n) => n + 1);
      setWake({ state: "off", message: null });
    }
  }, []);

  const setCapture = useCallback((c: Capture, on: boolean) => {
    setCaptures((prev) => {
      if (prev.has(c) === on) return prev;
      const next = new Set(prev);
      if (on) next.add(c);
      else next.delete(c);
      return next;
    });
  }, []);

  const stopSpeaking = useCallback(() => {
    playerRef.current?.stop();
    setSpeaking(false);
  }, []);

  const speak = useCallback(async (text: string) => {
    playerRef.current ??= new SpeechPlayer();
    try {
      await playerRef.current.say(text, () => setSpeaking(true));
    } finally {
      setSpeaking(false);
    }
  }, []);

  // Wake word: listen while enabled, not paused, and not already recording (one capture at a time).
  const recording = captures.has("record");
  const wantWake = prefs.wake_word_enabled && !paused && !recording;
  useEffect(() => {
    if (!wantWake) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- reflect that listening stopped
      setWake((w) => (w.state === "error" ? w : { state: paused ? "paused" : "off", message: null }));
      return;
    }
    let disposed = false;
    const listener = new WakeListener({
      onReady: () => {
        if (disposed) return;
        setWake({ state: "on", message: null });
        setCapture("wake", true);
      },
      onWake: () => {
        playerRef.current?.stop();
        if (wakeSubs.current.size) wakeSubs.current.forEach((cb) => cb());
        else pendingWake.current = true;
      },
      onClose: (reason) => {
        setCapture("wake", false);
        if (!disposed) setWake({ state: "error", message: reason });
      },
    });
    setWake({ state: "starting", message: null });
    listener.start().catch((err: unknown) => {
      setCapture("wake", false);
      if (!disposed)
        setWake({ state: "error", message: err instanceof Error ? err.message : "Wake word could not start." });
    });
    return () => {
      disposed = true;
      listener.stop();
      setCapture("wake", false);
    };
  }, [wantWake, paused, attempt, setCapture]);

  // A wake heard on another page opens the chat, which then picks up the pending wake.
  useEffect(() => {
    const id = window.setInterval(() => {
      if (pendingWake.current && !pathname.startsWith("/conversations")) router.push("/conversations");
    }, 300);
    return () => window.clearInterval(id);
  }, [pathname, router]);

  const onWake = useCallback((cb: () => void) => {
    wakeSubs.current.add(cb);
    if (pendingWake.current) {
      pendingWake.current = false;
      window.setTimeout(cb, 0);
    }
    return () => void wakeSubs.current.delete(cb);
  }, []);

  const onMute = useCallback((cb: () => void) => {
    muteSubs.current.add(cb);
    return () => void muteSubs.current.delete(cb);
  }, []);

  const muteAll = useCallback(() => {
    muteSubs.current.forEach((cb) => cb());
    setPaused(true);
    setWake((w) => (w.state === "off" ? w : { state: "paused", message: null }));
  }, []);

  const resumeWake = useCallback(() => {
    setPaused(false);
    setAttempt((n) => n + 1);
    setWake({ state: "off", message: null });
  }, []);

  const value = useMemo<VoiceContextValue>(
    () => ({
      prefs,
      ensurePrefs,
      setPrefs,
      captures,
      setCapture,
      speaking,
      speak,
      stopSpeaking,
      wake,
      muteAll,
      resumeWake,
      onWake,
      onMute,
    }),
    [prefs, ensurePrefs, setPrefs, captures, setCapture, speaking, speak, stopSpeaking, wake, muteAll, resumeWake, onWake, onMute],
  );
  return <VoiceContext.Provider value={value}>{children}</VoiceContext.Provider>;
}

export function useVoice(): VoiceContextValue {
  const ctx = useContext(VoiceContext);
  if (!ctx) throw new Error("useVoice must be used inside VoiceProvider");
  return ctx;
}
