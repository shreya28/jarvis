"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { LogOut, Moon, Sun } from "lucide-react";
import { JarvisMark, Wordmark } from "@/components/brand";
import { SystemStatus } from "@/components/system-status";
import { Button, Panel } from "@/components/ui";
import { auth } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { useTheme } from "@/lib/theme";

function greeting(date: Date): string {
  const h = date.getHours();
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
}

export default function Home() {
  const router = useRouter();
  const { status, user, signOut } = useAuth();
  const { theme, toggle } = useTheme();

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
    <div className="mx-auto flex min-h-dvh max-w-5xl flex-col px-5 sm:px-8">
      <header className="flex h-16 items-center justify-between border-b border-border">
        <Wordmark />
        <nav aria-label="Account" className="flex items-center gap-1">
          <Button
            variant="ghost"
            className="h-9 px-2.5"
            onClick={toggle}
            aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
          >
            {theme === "dark" ? <Sun className="size-4" aria-hidden /> : <Moon className="size-4" aria-hidden />}
          </Button>
          <Button variant="ghost" className="h-9" onClick={() => void signOut()}>
            <LogOut className="size-4" aria-hidden />
            Sign out
          </Button>
        </nav>
      </header>

      <main className="flex-1 py-10">
        <p className="text-sm text-muted">{greeting(new Date())},</p>
        <h1 className="mt-1 font-[family-name:var(--font-display)] text-3xl font-semibold tracking-tight text-ink">
          {user.display_name}
        </h1>

        <div className="mt-8 grid gap-6 md:grid-cols-[1.2fr_1fr]">
          <SystemStatus />
          <Panel>
            <h2 className="text-sm font-semibold tracking-wide text-ink">Account</h2>
            <dl className="mt-4 space-y-3 text-sm">
              <div className="flex justify-between gap-4">
                <dt className="text-muted">Email</dt>
                <dd className="truncate text-ink-2">{user.email}</dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-muted">Role</dt>
                <dd className="capitalize text-ink-2">{user.role}</dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-muted">Member since</dt>
                <dd className="text-ink-2">{new Date(user.created_at).toLocaleDateString()}</dd>
              </div>
            </dl>
          </Panel>
        </div>
      </main>

      <footer className="border-t border-border py-5 text-xs text-muted">
        JARVIS core · Phase 1 foundation · all services bound to this machine
      </footer>
    </div>
  );
}
