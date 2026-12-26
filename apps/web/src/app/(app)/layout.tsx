"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { JarvisMark } from "@/components/brand";
import { CommandPalette, useCommandPaletteHotkey } from "@/components/shell/command-palette";
import { Sidebar } from "@/components/shell/sidebar";
import { Topbar } from "@/components/shell/topbar";
import { auth, settings } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { computer, desktopBridge } from "@/lib/computer";
import { useMotionPrefs } from "@/lib/motion-prefs";
import { NotificationsProvider } from "@/lib/notifications-context";
import { useTheme } from "@/lib/theme";
import { VoiceProvider } from "@/lib/voice-context";

/** In the JARVIS desktop app, its emergency-stop shortcut and tray item stop computer use at once. */
function EmergencyStop() {
  useEffect(() => {
    const bridge = desktopBridge();
    if (!bridge) return;
    return bridge.onEmergencyStop(() => {
      void computer.stop().catch(() => undefined);
    });
  }, []);
  return null;
}

/** Applies the server-side preferences once per sign-in so every device looks the same. */
function PreferencesSync() {
  const { setPref } = useTheme();
  const { setPref: setMotion } = useMotionPrefs();
  useEffect(() => {
    settings
      .get()
      .then((s) => {
        setPref(s.theme);
        setMotion(s.reduced_motion);
      })
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per mount
  }, []);
  return null;
}

export default function AppLayout({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { status } = useAuth();
  const [palette, setPalette] = useState(false);
  const openPalette = useCallback(() => setPalette(true), []);
  const closePalette = useCallback(() => setPalette(false), []);
  useCommandPaletteHotkey(openPalette);

  useEffect(() => {
    if (status !== "signed-out") return;
    auth
      .status()
      .then((s) => router.replace(s.setup_required ? "/setup" : "/login"))
      .catch(() => router.replace("/login"));
  }, [status, router]);

  if (status !== "signed-in") {
    return (
      <main className="grid min-h-dvh place-items-center" aria-busy="true">
        <JarvisMark className="size-12 animate-pulse" />
        <span className="sr-only">Loading JARVIS…</span>
      </main>
    );
  }

  return (
    <NotificationsProvider>
      <VoiceProvider>
      <PreferencesSync />
      <EmergencyStop />
      <a
        href="#main"
        className="sr-only z-50 rounded bg-accent px-3 py-2 text-accent-ink focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>
      <div className="flex min-h-dvh">
        <Sidebar />
        <div className="flex min-w-0 flex-1 flex-col">
          <Topbar onOpenPalette={openPalette} />
          <main id="main" tabIndex={-1} className="flex-1 px-4 py-8 outline-none sm:px-8">
            <div className="mx-auto w-full max-w-6xl">{children}</div>
          </main>
        </div>
      </div>
      <CommandPalette open={palette} onClose={closePalette} />
      </VoiceProvider>
    </NotificationsProvider>
  );
}
