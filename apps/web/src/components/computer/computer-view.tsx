"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CircleStop, Globe, ImageIcon, Monitor, MousePointerClick } from "lucide-react";
import { Alert, Badge, Button, EmptyState, PageHeader, Panel, Skeleton, Switch } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  computer,
  LEVEL_LABEL,
  outcome,
  sessionLine,
  TARGET_LABEL,
  type ComputerAction,
  type ComputerStatus,
} from "@/lib/computer";
import { useAsync } from "@/lib/use-async";

const POLL_MS = 3000;

function time(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function Screenshot({ id }: { id: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!open || url || failed) return;
    let cancelled = false;
    computer
      .screenshot(id)
      .then((u) => (cancelled ? URL.revokeObjectURL(u) : setUrl(u)))
      .catch(() => setFailed(true));
    return () => {
      cancelled = true;
    };
  }, [open, url, failed, id]);
  useEffect(() => () => void (url && URL.revokeObjectURL(url)), [url]);
  return (
    <div className="mt-2">
      <Button variant="ghost" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <ImageIcon className="size-4" aria-hidden /> {open ? "Hide screenshot" : "Show screenshot"}
      </Button>
      {open && failed && <p className="mt-1 text-xs text-muted">That screenshot is no longer kept.</p>}
      {open && url && (
        // eslint-disable-next-line @next/next/no-img-element -- a private blob URL, not an optimisable asset
        <img
          src={url}
          alt="What JARVIS saw after this action"
          className="mt-2 max-h-80 w-auto rounded-[var(--radius-md)] border border-border"
        />
      )}
    </div>
  );
}

function ActionRow({ a }: { a: ComputerAction }) {
  const result = outcome(a);
  const checks = a.verification?.checks ?? [];
  return (
    <li className="border-b border-border py-4 last:border-b-0">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-muted tabular-nums">{time(a.created_at)}</span>
        <Badge>{TARGET_LABEL[a.target] ?? a.target}</Badge>
        <Badge tone={a.level >= 3 ? "accent" : "neutral"}>{LEVEL_LABEL[a.level] ?? `L${a.level}`}</Badge>
        <Badge tone={result.tone}>{result.label}</Badge>
      </div>
      <p className="mt-1.5 text-sm text-ink">{a.summary}</p>
      {checks.length > 0 && (
        <ul className="mt-1 flex flex-col gap-0.5 text-[13px]" aria-label="Checks">
          {checks.map((c) => (
            <li key={c.check} className={c.ok ? "text-success" : "text-danger"}>
              {c.ok ? "✓" : "✗"} {c.check}
            </li>
          ))}
        </ul>
      )}
      {a.error && <p className="mt-1 text-[13px] text-warning">{a.error}</p>}
      {a.run_id && (
        <Link href={`/agents?run=${a.run_id}`} className="mt-1 inline-block text-xs text-accent hover:underline">
          From an agent run
        </Link>
      )}
      {a.screenshot && <Screenshot id={a.id} />}
    </li>
  );
}

export function ComputerView() {
  const status = useAsync(() => computer.status(), []);
  const actions = useAsync(() => computer.actions(), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const reloadStatus = status.reload;
  const reloadActions = actions.reload;

  const refresh = useCallback(async () => {
    await Promise.all([reloadStatus(), reloadActions()]);
  }, [reloadStatus, reloadActions]);

  useEffect(() => {
    const t = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, POLL_MS);
    return () => window.clearInterval(t);
  }, [refresh]);

  async function act(fn: () => Promise<ComputerStatus>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
    } finally {
      setBusy(false);
    }
  }

  const s = status.data;
  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-8">
      <PageHeader
        title="Computer use"
        description="The Browser and Desktop agents can open pages and apps, type, press, create files and run commands, observing and verifying every step. Nothing happens while this is off."
        actions={
          s?.enabled && (
            <Button variant="danger" onClick={() => act(computer.stop)} loading={busy}>
              <CircleStop className="size-4" aria-hidden /> Stop now
            </Button>
          )
        }
      />
      {error && (
        <div className="mb-6">
          <Alert requestId={error.requestId}>{error.message}</Alert>
        </div>
      )}
      {status.status === "error" && <Alert requestId={status.error.requestId}>{status.error.message}</Alert>}
      {!s && status.status === "loading" && <Skeleton className="h-40" />}
      {s && (
        <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
          <Panel>
            <Switch
              checked={s.enabled}
              disabled={busy}
              onChange={(v) => act(() => computer.setEnabled(v))}
              label="Let JARVIS operate this computer"
              description="Only through the Browser and Desktop agents, inside the permission tiers. Turning it off stops everything at once."
            />
            <p role="status" aria-label="Computer use status" className="mt-4 text-sm text-ink-2">
              {sessionLine(s)}
            </p>
            {s.session?.status === "ended" && s.session.end_reason && (
              <p className="mt-1 text-xs text-muted">Last session {s.session.end_reason}.</p>
            )}
          </Panel>
          <Panel>
            <h2 className="text-sm font-semibold text-ink">Right now</h2>
            <ul className="mt-3 flex flex-col gap-2 text-sm text-ink-2">
              <li className="flex items-center gap-2">
                <Globe className="size-4 text-muted" aria-hidden />
                {s.browser_open ? "JARVIS's browser is open" : "Browser closed"}
              </li>
              <li className="flex items-center gap-2">
                <Monitor className="size-4 text-muted" aria-hidden />
                {s.desktop_available
                  ? s.windows.length
                    ? `Controlling ${s.windows.map((w) => w.app).join(", ")}`
                    : "No windows controlled"
                  : s.desktop_note || "Desktop control is not available here"}
              </li>
            </ul>
            <p className="mt-3 text-xs text-muted">
              Apps it may open: {s.apps.map((a) => a.title).join(", ") || "none"}. Files and commands live in the{" "}
              {s.project_id ? (
                <Link className="text-accent hover:underline" href={`/workspace/${s.project_id}`}>
                  Computer project
                </Link>
              ) : (
                "Computer project"
              )}
              .
            </p>
          </Panel>
        </div>
      )}

      <Panel className="mt-6">
        <h2 className="text-sm font-semibold text-ink">Permission tiers</h2>
        <ul className="mt-2 grid gap-1 text-[13px] text-ink-2 sm:grid-cols-2">
          <li><strong className="text-ink">L1</strong> looking: open a page, read a window or file.</li>
          <li><strong className="text-ink">L2</strong> reversible: type, press ordinary buttons, write a file.</li>
          <li><strong className="text-ink">L3</strong> your approval: submit or send, delete, close a window, run a command.</li>
          <li><strong className="text-ink">L4</strong> approval with a typed code: anything that pays, orders or transfers.</li>
        </ul>
        <p className="mt-2 text-xs text-muted">
          Never: signing in, CAPTCHAs, one-time codes, passwords, PINs or card numbers, or windows JARVIS did not open.
        </p>
      </Panel>

      <section className="mt-8" aria-labelledby="computer-log">
        <h2 id="computer-log" className="mb-3 text-lg font-semibold text-ink">
          What JARVIS did
        </h2>
        {actions.status === "loading" && <Skeleton className="h-32" />}
        {actions.data && actions.data.length === 0 && (
          <EmptyState icon={<MousePointerClick className="size-6" aria-hidden />} title="No actions yet">
            Ask an agent to do something on a website or in an app, for example in Agents: “Open notepad and type
            a shopping list”.
          </EmptyState>
        )}
        {actions.data && actions.data.length > 0 && (
          <Panel>
            <ul aria-label="Computer actions">
              {actions.data.map((a) => (
                <ActionRow key={a.id} a={a} />
              ))}
            </ul>
          </Panel>
        )}
      </section>
    </div>
  );
}
