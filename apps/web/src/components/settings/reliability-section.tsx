"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { Alert, Badge, Button, Skeleton } from "@/components/ui";
import { ApiError, system, type Reliability } from "@/lib/api";
import { breakerLabel, reliabilitySummary, SERVICE_LABELS, telemetryLabel } from "./reliability-utils";

const POLL_MS = 10_000;

export function ReliabilitySection() {
  const [data, setData] = useState<Reliability | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [resetting, setResetting] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await system.reliability());
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the reliability status.");
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial fetch on mount
    void load();
    const id = window.setInterval(() => void load(), POLL_MS);
    return () => window.clearInterval(id);
  }, [load]);

  const reset = async (name: string) => {
    setResetting(name);
    try {
      await system.resetBreaker(name);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reset it.");
    } finally {
      setResetting(null);
    }
  };

  if (!data) return error ? <Alert>{error}</Alert> : <Skeleton className="h-40" />;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm text-ink-2" role="status">
          {reliabilitySummary(data)}
        </p>
        <Button variant="ghost" className="h-8 px-2.5" onClick={() => void load()} aria-label="Check reliability again">
          <RefreshCw className="size-4" aria-hidden />
        </Button>
      </div>
      {error && <Alert>{error}</Alert>}

      <section aria-label="Services">
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Services</h3>
        <ul className="divide-y divide-border rounded-[var(--radius-md)] border border-border">
          {data.services.map((s) => (
            <li key={s.name} className="flex items-center justify-between gap-2 px-3 py-2 text-sm">
              <span className="text-ink">{SERVICE_LABELS[s.name] ?? s.name}</span>
              <Badge tone={s.status === "ok" ? "success" : "danger"}>
                {s.status === "ok" ? `Up · ${s.latency_ms} ms` : "Down"}
              </Badge>
            </li>
          ))}
        </ul>
      </section>

      <section aria-label="Model providers">
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Model providers</h3>
        <ul className="divide-y divide-border rounded-[var(--radius-md)] border border-border">
          {data.providers.map((p) => {
            const s = breakerLabel(p);
            return (
              <li key={p.name} aria-label={`${p.label}: ${s.label}`} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-sm">
                <div className="min-w-0">
                  <p className="text-ink">{p.label}</p>
                  <p className="text-xs text-muted">{s.detail}</p>
                  {p.state !== "closed" && p.last_error && (
                    <p className="mt-0.5 truncate font-mono text-[11px] text-muted" title={p.last_error}>
                      Last error: {p.last_error}
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={s.tone}>{s.label}</Badge>
                  {p.configured && p.state !== "closed" && (
                    <Button
                      variant="outline"
                      className="h-8 px-2.5 text-xs"
                      disabled={resetting === p.name}
                      onClick={() => void reset(p.name)}
                    >
                      Try again now
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      </section>

      <section aria-label="Agent runs">
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Agent runs</h3>
        <dl className="grid gap-3 text-sm sm:grid-cols-3">
          <div>
            <dt className="text-muted">Running now</dt>
            <dd className="text-ink-2">{data.agents.active_runs}</dd>
          </div>
          <div>
            <dt className="text-muted">Resumed after a restart (24 h)</dt>
            <dd className="text-ink-2">{data.agents.resumed_24h}</dd>
          </div>
          <div>
            <dt className="text-muted">Stopped after repeated interruptions (24 h)</dt>
            <dd className="text-ink-2">{data.agents.gave_up_24h}</dd>
          </div>
        </dl>
        <p className="mt-2 text-xs text-muted">
          Every step is saved as it finishes. If JARVIS stops mid-task, it picks the task up again within about{" "}
          {data.agents.lease_seconds + Math.ceil(data.agents.sweep_seconds)} s of starting, without repeating
          changes it already made. A task interrupted more than {data.agents.max_resumes} times is stopped and you
          are told.
          {data.agents.interrupted_actions_24h > 0 &&
            ` ${data.agents.interrupted_actions_24h} approved action(s) were interrupted in the last day: check the Agents page.`}
        </p>
      </section>

      <p className="text-xs text-muted">{telemetryLabel(data.telemetry_exporters)}</p>
    </div>
  );
}
