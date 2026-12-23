"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { ApiError, system, type Readiness, type SystemInfo } from "@/lib/api";
import { cn } from "@/lib/cn";
import { Button, Panel } from "@/components/ui";

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; readiness: Readiness; info: SystemInfo | null; checkedAt: Date };

const LABELS: Record<string, string> = { postgres: "Database (PostgreSQL)", redis: "Cache & events (Redis)" };

export function SystemStatus({ onHealth }: { onHealth?: (healthy: boolean | null) => void }) {
  const [state, setState] = useState<State>({ kind: "loading" });

  const load = useCallback(async () => {
    setState((s) => (s.kind === "ready" ? s : { kind: "loading" }));
    try {
      const [readiness, info] = await Promise.all([system.readiness(), system.info().catch(() => null)]);
      setState({ kind: "ready", readiness, info, checkedAt: new Date() });
      onHealth?.(readiness.status === "ok");
    } catch (err) {
      onHealth?.(false);
      setState({ kind: "error", message: err instanceof ApiError ? err.message : "Status check failed." });
    }
  }, [onHealth]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial fetch on mount
    void load();
    const id = window.setInterval(load, 30_000);
    return () => window.clearInterval(id);
  }, [load]);

  return (
    <Panel>
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-sm font-semibold tracking-wide text-ink">Core systems</h2>
          <p className="mt-1 text-xs text-muted">Live readiness checks from the JARVIS API.</p>
        </div>
        <Button variant="ghost" className="h-8 px-2.5" onClick={() => void load()} aria-label="Re-check systems">
          <RefreshCw className="size-4" aria-hidden />
        </Button>
      </div>

      <div aria-live="polite" className="mt-5">
        {state.kind === "loading" && <p className="text-sm text-muted">Checking systems…</p>}
        {state.kind === "error" && <p className="text-sm text-danger">{state.message}</p>}
        {state.kind === "ready" && (
          <>
            <ul className="divide-y divide-border">
              {state.readiness.checks.map((c) => (
                <li key={c.name} className="flex items-center justify-between py-3 text-sm">
                  <span className="flex items-center gap-2.5 text-ink-2">
                    <span
                      className={cn(
                        "size-2 rounded-full",
                        c.status === "ok" ? "bg-success shadow-[0_0_10px_var(--success)]" : "bg-danger",
                      )}
                      aria-hidden
                    />
                    {LABELS[c.name] ?? c.name}
                  </span>
                  <span className={cn("font-mono text-xs", c.status === "ok" ? "text-muted" : "text-danger")}>
                    {c.status === "ok" ? `${c.latency_ms} ms` : `down (${c.error ?? "unreachable"})`}
                  </span>
                </li>
              ))}
            </ul>
            <dl className="mt-4 grid grid-cols-3 gap-3 border-t border-border pt-4 text-xs">
              <div>
                <dt className="text-muted">Version</dt>
                <dd className="mt-0.5 font-mono text-ink-2">{state.readiness.version}</dd>
              </div>
              <div>
                <dt className="text-muted">Environment</dt>
                <dd className="mt-0.5 font-mono text-ink-2">{state.info?.environment ?? "—"}</dd>
              </div>
              <div>
                <dt className="text-muted">Schema</dt>
                <dd className="mt-0.5 truncate font-mono text-ink-2">{state.info?.migration_revision ?? "—"}</dd>
              </div>
            </dl>
            <p className="mt-3 text-[11px] text-muted">
              Checked {state.checkedAt.toLocaleTimeString()}
            </p>
          </>
        )}
      </div>
    </Panel>
  );
}
