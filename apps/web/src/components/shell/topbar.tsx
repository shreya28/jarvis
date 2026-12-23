"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Bell, LogOut, Menu, Mic, MicOff, Moon, Search, Sun, X } from "lucide-react";
import { motion } from "motion/react";
import { SidebarContent } from "@/components/shell/sidebar";
import { NAV_ALL, isActive } from "@/components/shell/nav";
import { Button } from "@/components/ui";
import { useAuth } from "@/lib/auth-context";
import { useReducedMotion } from "@/lib/motion-prefs";
import { useNotifications } from "@/lib/notifications-context";
import { useTheme } from "@/lib/theme";
import { useVoice } from "@/lib/voice-context";

/** Shown whenever any part of JARVIS has the microphone open. One click stops all capture. */
function MicIndicator() {
  const { captures, muteAll, wake, resumeWake, prefs } = useVoice();
  const on = captures.size > 0;
  if (on) {
    const what = captures.has("record") ? "recording" : "listening for the wake word";
    return (
      <button
        type="button"
        onClick={muteAll}
        aria-label={`Microphone on, ${what}. Turn microphone off`}
        className="inline-flex h-8 items-center gap-1.5 rounded-full border border-danger/50 bg-danger/10 px-2.5 text-xs font-medium text-ink transition-colors hover:bg-danger/20"
      >
        <span aria-hidden className="size-2 animate-pulse rounded-full bg-danger" />
        <Mic className="size-3.5" aria-hidden />
        <span className="hidden sm:inline">Mic on</span>
      </button>
    );
  }
  if (prefs.wake_word_enabled && wake.state === "paused") {
    return (
      <button
        type="button"
        onClick={resumeWake}
        aria-label="Microphone off. Resume wake word listening"
        className="inline-flex h-8 items-center gap-1.5 rounded-full border border-border px-2.5 text-xs text-muted transition-colors hover:text-ink"
      >
        <MicOff className="size-3.5" aria-hidden />
        <span className="hidden sm:inline">Mic off</span>
      </button>
    );
  }
  return null;
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join("");
}

export function Topbar({ onOpenPalette }: { onOpenPalette: () => void }) {
  const pathname = usePathname();
  const { user, signOut } = useAuth();
  const { theme, toggle } = useTheme();
  const { unread } = useNotifications();
  const reduced = useReducedMotion();
  const [drawer, setDrawer] = useState(false);
  const closeRef = useRef<HTMLButtonElement>(null);
  const current = NAV_ALL.find((n) => isActive(pathname, n.href));

  useEffect(() => {
    if (!drawer) return;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setDrawer(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawer]);

  return (
    <>
      <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-border bg-bg/75 px-4 backdrop-blur sm:px-6">
        <Button
          variant="ghost"
          className="h-9 px-2 lg:hidden"
          onClick={() => setDrawer(true)}
          aria-label="Open navigation"
          aria-expanded={drawer}
        >
          <Menu className="size-5" aria-hidden />
        </Button>
        <p className="truncate text-sm font-medium text-ink">{current?.label ?? "JARVIS"}</p>

        <button
          type="button"
          onClick={onOpenPalette}
          className="ml-auto hidden h-9 w-64 items-center gap-2 rounded-[var(--radius-md)] border border-border bg-surface px-3 text-sm text-muted transition-colors hover:border-border-strong hover:text-ink-2 md:flex"
        >
          <Search className="size-4" aria-hidden />
          Search or jump to…
          <kbd className="ml-auto font-mono text-[10px]">Ctrl K</kbd>
        </button>
        <Button variant="ghost" className="ml-auto h-9 px-2.5 md:hidden" onClick={onOpenPalette} aria-label="Search">
          <Search className="size-4" aria-hidden />
        </Button>

        <MicIndicator />
        <Link
          href="/notifications"
          aria-label={unread ? `Notifications, ${unread} unread` : "Notifications"}
          className="relative inline-flex size-9 items-center justify-center rounded-[var(--radius-md)] text-ink-2 transition-colors hover:bg-surface-hover hover:text-ink"
        >
          <Bell className="size-4" aria-hidden />
          {unread > 0 && (
            <span
              aria-hidden
              className="absolute top-1.5 right-1.5 size-2 rounded-full bg-accent shadow-[0_0_8px_var(--glow)]"
            />
          )}
        </Link>
        <Button
          variant="ghost"
          className="h-9 px-2.5"
          onClick={toggle}
          aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
        >
          {theme === "dark" ? <Sun className="size-4" aria-hidden /> : <Moon className="size-4" aria-hidden />}
        </Button>
        {user && (
          <div className="ml-1 flex items-center gap-2 border-l border-border pl-3">
            <span
              aria-hidden
              className="grid size-8 place-items-center rounded-full border border-border-strong bg-surface-2 text-xs font-semibold text-ink"
            >
              {initials(user.display_name)}
            </span>
            <span className="hidden max-w-36 truncate text-sm text-ink-2 xl:inline">{user.display_name}</span>
            <Button variant="ghost" className="h-9 px-2.5" onClick={() => void signOut()} aria-label="Sign out">
              <LogOut className="size-4" aria-hidden />
            </Button>
          </div>
        )}
      </header>

      <>
        {drawer && (
          <div className="fixed inset-0 z-40 lg:hidden">
            <motion.div
              className="absolute inset-0 bg-black/50"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: reduced ? 0 : 0.15 }}
              onClick={() => setDrawer(false)}
              aria-hidden
            />
            <motion.div
              role="dialog"
              aria-modal="true"
              aria-label="Navigation"
              className="absolute inset-y-0 left-0 w-72 border-r border-border bg-bg-elevated"
              initial={{ x: reduced ? 0 : -24, opacity: 0 }}
              animate={{ x: 0, opacity: 1 }}
              transition={{ duration: reduced ? 0 : 0.2, ease: [0.16, 1, 0.3, 1] }}
            >
              <Button
                ref={closeRef}
                variant="ghost"
                className="absolute top-3 right-3 h-8 px-2"
                onClick={() => setDrawer(false)}
                aria-label="Close navigation"
              >
                <X className="size-4" aria-hidden />
              </Button>
              <SidebarContent onNavigate={() => setDrawer(false)} />
            </motion.div>
          </div>
        )}
      </>
    </>
  );
}
