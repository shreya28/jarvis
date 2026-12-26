"use client";

import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Play, ShieldAlert } from "lucide-react";
import { Alert, Badge, Button, type BadgeTone } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { actorLabel, STATUS_LABEL, workspace, type CommandRun, type CommandStatus, type LiveEvent } from "@/lib/workspace";

const TONE: Record<CommandStatus, BadgeTone> = {
  running: "accent",
  succeeded: "success",
  failed: "danger",
  timed_out: "warning",
  refused: "warning",
};

/**
 * Runs allow-listed commands in the project folder. Output streams over the project socket; the final
 * output is also stored, so the list survives a reload. Not a sandbox, and it says so.
 */
export function TerminalPanel({
  projectId,
  subscribe,
}: {
  projectId: string;
  subscribe: (fn: (e: LiveEvent) => void) => () => void;
}) {
  const inputId = useId();
  const [command, setCommand] = useState("");
  const [runs, setRuns] = useState<CommandRun[]>([]);
  const [help, setHelp] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const outputRef = useRef<HTMLPreElement>(null);

  const load = useCallback(async () => {
    try {
      setRuns(await workspace.commands(projectId));
    } catch (err) {
      if (err instanceof ApiError) setError(err);
    }
  }, [projectId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- load earlier commands on mount
    void load();
    void workspace.commandHelp().then((h) => setHelp(h.help), () => undefined);
  }, [load]);

  useEffect(
    () =>
      subscribe((e) => {
        if (e.type === "command_started") void load();
        if (e.type === "command_output")
          setRuns((rs) => rs.map((r) => (r.id === e.id ? { ...r, output: r.output + e.text } : r)));
        if (e.type === "command_finished") void load();
      }),
    [subscribe, load],
  );

  const latest = runs[0];
  useEffect(() => {
    const el = outputRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [latest?.output]);

  async function run(e: FormEvent) {
    e.preventDefault();
    const text = command.trim();
    if (!text) return;
    setBusy(true);
    setError(null);
    try {
      const started = await workspace.run(projectId, text);
      setRuns((rs) => [started, ...rs.filter((r) => r.id !== started.id)]);
      // Clear the box only if it still holds what was sent; the owner may already be typing the next one.
      setCommand((c) => (c.trim() === text ? "" : c));
    } catch (err) {
      if (err instanceof ApiError) setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex gap-2 rounded-[var(--radius-md)] border border-warning/40 bg-warning/10 p-3 text-xs text-ink-2">
        <ShieldAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
        <p>
          Not a sandbox. Commands run on this PC as you, inside the project folder, and only from an
          allow-list (python, pytest, node, npm test/run, local git, ls, cat). No pipes, redirects or
          chaining; JARVIS settings and keys are not passed in.
        </p>
      </div>
      <form onSubmit={run} className="flex gap-2" aria-label="Run a command">
        <label htmlFor={inputId} className="sr-only">
          Command
        </label>
        <input
          id={inputId}
          value={command}
          onChange={(e) => setCommand(e.target.value)}
          placeholder="pytest -q"
          spellCheck={false}
          autoComplete="off"
          maxLength={500}
          className="h-10 min-w-0 flex-1 rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3 font-mono text-[13px] text-ink placeholder:text-muted focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft"
        />
        <Button type="submit" loading={busy} disabled={!command.trim()}>
          <Play className="size-4" aria-hidden /> Run
        </Button>
      </form>
      {help && (
        <details className="text-xs text-ink-2">
          <summary className="cursor-pointer text-muted">What can I run?</summary>
          <pre className="mt-2 whitespace-pre-wrap font-mono text-[12px]">{help}</pre>
        </details>
      )}
      {error && <Alert requestId={error.requestId}>{error.message}</Alert>}

      {latest && (
        <section aria-label="Latest command" className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <code className="truncate font-mono text-[13px] text-ink">$ {latest.command}</code>
            <Badge tone={TONE[latest.status]}>
              {STATUS_LABEL[latest.status]}
              {latest.exit_code !== null && latest.status !== "succeeded" ? ` (${latest.exit_code})` : ""}
            </Badge>
          </div>
          <pre
            ref={outputRef}
            tabIndex={0}
            aria-label="Command output"
            aria-live="polite"
            className="max-h-80 min-h-24 overflow-auto rounded-[var(--radius-md)] border border-border bg-bg p-3 font-mono text-[12px] leading-relaxed whitespace-pre-wrap text-ink-2"
          >
            {latest.output || (latest.status === "running" ? "Running…" : "(no output)")}
          </pre>
          <p className="text-xs text-muted">
            {actorLabel(latest.actor)}
            {latest.duration_ms !== null ? ` · ${(latest.duration_ms / 1000).toFixed(1)} s` : ""}
            {latest.truncated ? " · output was cut short" : ""}
          </p>
        </section>
      )}

      {runs.length > 1 && (
        <section aria-label="Earlier commands">
          <h3 className="mb-1 text-xs font-semibold text-muted uppercase">Earlier</h3>
          <ul className="flex flex-col gap-1">
            {runs.slice(1, 10).map((r) => (
              <li key={r.id}>
                <details className="text-xs">
                  <summary className="flex cursor-pointer items-center justify-between gap-2">
                    <code className="truncate font-mono text-ink-2">$ {r.command}</code>
                    <Badge tone={TONE[r.status]}>{STATUS_LABEL[r.status]}</Badge>
                  </summary>
                  <pre className="mt-1 max-h-48 overflow-auto rounded border border-border bg-bg p-2 font-mono text-[11.5px] whitespace-pre-wrap text-ink-2">
                    {r.output || "(no output)"}
                  </pre>
                </details>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
