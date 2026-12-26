"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import { ArrowRight, Bell, CheckCircle2, Circle, CircleDashed } from "lucide-react";
import { JarvisOrb, ORB_LABELS, type OrbState } from "@/components/orb/jarvis-orb";
import { SystemStatus } from "@/components/system-status";
import { Badge, Panel, Skeleton } from "@/components/ui";
import { activity, notifications } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { CAPABILITIES } from "@/lib/capabilities";
import { greeting, relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

function RecentActivity() {
  const { status, data } = useAsync(() => activity.list({ limit: 6 }));
  return (
    <Panel>
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold tracking-wide text-ink">Recent activity</h2>
        <Link href="/activity" className="inline-flex items-center gap-1 text-xs text-accent hover:underline">
          All activity <ArrowRight className="size-3" aria-hidden />
        </Link>
      </div>
      <div className="mt-4">
        {status === "loading" && (
          <div className="space-y-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-5" />
            ))}
          </div>
        )}
        {status === "error" && <p className="text-sm text-danger">Could not load activity.</p>}
        {status === "ready" && data.items.length === 0 && <p className="text-sm text-muted">Nothing yet.</p>}
        {status === "ready" && data.items.length > 0 && (
          <ol className="space-y-3">
            {data.items.map((a) => (
              <li key={a.id} className="flex items-baseline justify-between gap-3 text-sm">
                <span className="truncate text-ink-2">{a.label}</span>
                <time dateTime={a.created_at} className="shrink-0 text-xs text-muted">
                  {relativeTime(a.created_at)}
                </time>
              </li>
            ))}
          </ol>
        )}
      </div>
    </Panel>
  );
}

function Inbox() {
  const { status, data } = useAsync(() => notifications.list({ unreadOnly: true, limit: 4 }));
  return (
    <Panel>
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold tracking-wide text-ink">Needs your attention</h2>
        <Link href="/notifications" className="inline-flex items-center gap-1 text-xs text-accent hover:underline">
          Notifications <ArrowRight className="size-3" aria-hidden />
        </Link>
      </div>
      <div className="mt-4">
        {status === "loading" && <Skeleton className="h-12" />}
        {status === "error" && <p className="text-sm text-danger">Could not load notifications.</p>}
        {status === "ready" && data.items.length === 0 && (
          <p className="flex items-center gap-2 text-sm text-muted">
            <Bell className="size-4" aria-hidden /> You are all caught up.
          </p>
        )}
        {status === "ready" && data.items.length > 0 && (
          <ul className="space-y-3">
            {data.items.map((n) => (
              <li key={n.id} className="text-sm">
                <p className="font-medium text-ink">{n.title}</p>
                <p className="text-xs text-muted">{relativeTime(n.created_at)}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Panel>
  );
}

function Capabilities() {
  return (
    <Panel>
      <h2 className="text-sm font-semibold tracking-wide text-ink">Capabilities</h2>
      <p className="mt-1 text-xs text-muted">
        What this installation can do today. Nothing is marked live before its tests pass.
      </p>
      <ul className="mt-4 grid grid-cols-1 gap-x-6 gap-y-2.5 sm:grid-cols-2">
        {CAPABILITIES.map((c) => (
          <li key={c.name} className="flex min-w-0 items-center justify-between gap-3 text-sm">
            <span className="flex min-w-0 items-center gap-2 text-ink-2">
              {c.status === "live" ? (
                <CheckCircle2 className="size-4 shrink-0 text-success" aria-hidden />
              ) : c.status === "blocked" ? (
                <CircleDashed className="size-4 shrink-0 text-warning" aria-hidden />
              ) : (
                <Circle className="size-4 shrink-0 text-muted" aria-hidden />
              )}
              <span className="truncate">{c.name}</span>
            </span>
            {c.status === "live" ? (
              <Badge tone="success">Live</Badge>
            ) : c.status === "ready" ? (
              <Badge tone="accent">Needs your setup</Badge>
            ) : c.status === "blocked" ? (
              <Badge tone="warning">Blocked</Badge>
            ) : (
              <Badge>Phase {c.phase}</Badge>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export default function CommandCentre() {
  const { user } = useAuth();
  const [orb, setOrb] = useState<OrbState>("idle");
  const onHealth = useCallback((ok: boolean | null) => setOrb(ok === false ? "error" : "idle"), []);

  return (
    <div className="space-y-6">
      <section className="relative overflow-hidden rounded-[var(--radius-lg)] border border-border bg-surface/60 px-6 py-8 sm:px-10">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 bg-[radial-gradient(60%_80%_at_80%_50%,var(--accent-soft),transparent)]"
        />
        <div className="relative flex flex-col items-center gap-8 md:flex-row md:justify-between">
          <div className="text-center md:text-left">
            <p className="text-sm text-muted">{greeting()},</p>
            <h1 className="mt-1 text-3xl font-semibold tracking-tight text-ink sm:text-4xl">{user?.display_name}</h1>
            <p className="mt-3 max-w-md text-[15px] text-ink-2">
              {orb === "error"
                ? "Some core systems are not responding. Details are in the panel below."
                : "Core systems are online. Conversation, memory and agents switch on as each phase lands."}
            </p>
            <p className="mt-4 inline-flex items-center gap-2 text-xs text-muted" aria-live="polite">
              <span
                aria-hidden
                className={
                  orb === "error"
                    ? "size-2 rounded-full bg-danger"
                    : "size-2 rounded-full bg-accent shadow-[0_0_8px_var(--glow)]"
                }
              />
              {ORB_LABELS[orb]}
            </p>
          </div>
          <JarvisOrb state={orb} size={220} />
        </div>
      </section>

      <div className="grid gap-6 lg:grid-cols-[1.25fr_1fr]">
        <SystemStatus onHealth={onHealth} />
        <Inbox />
      </div>
      <div className="grid gap-6 lg:grid-cols-[1fr_1.25fr]">
        <RecentActivity />
        <Capabilities />
      </div>
    </div>
  );
}
