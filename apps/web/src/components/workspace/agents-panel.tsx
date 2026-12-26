"use client";

import Link from "next/link";
import { useCallback, useEffect, useId, useState, type FormEvent } from "react";
import { Bot, ExternalLink, FileDown } from "lucide-react";
import { ApprovalCard } from "@/components/agents/approval-card";
import { RUN_STATUS, isActive } from "@/components/agents/agent-utils";
import { Markdown } from "@/components/chat/markdown";
import { Alert, Badge, Button } from "@/components/ui";
import { agents, ApiError, approvals, type Agent, type AgentRun, type Approval } from "@/lib/api";
import { slugify, workspace } from "@/lib/workspace";

const EXAMPLES = [
  "Write a function and its tests, then run the tests.",
  "Review the code for bugs and explain what you find.",
  "Write a README for this project.",
];

/**
 * Agents working on this project: start a run scoped to the project, watch it, approve what it asks for
 * (running a command or deleting a file always asks) and save a written result into the project.
 */
export function AgentsPanel({
  projectId,
  refreshKey,
  onFilesChanged,
  onOpenFile,
}: {
  projectId: string;
  refreshKey: number;
  onFilesChanged: () => void;
  onOpenFile: (path: string) => void;
}) {
  const goalId = useId();
  const [goal, setGoal] = useState("");
  const [runs, setRuns] = useState<AgentRun[] | null>(null);
  const [pending, setPending] = useState<Approval[]>([]);
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [saved, setSaved] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    try {
      const [r, a] = await Promise.all([agents.runs(20, projectId), approvals.list("pending")]);
      setRuns(r.items);
      const ids = new Set(r.items.map((x) => x.id));
      setPending(a.items.filter((x) => x.run_id && ids.has(x.run_id)));
    } catch (err) {
      if (err instanceof ApiError) setError(err);
    }
  }, [projectId]);

  useEffect(() => {
    void agents.list().then(
      (list: Agent[]) => setTitles(Object.fromEntries(list.map((a) => [a.name, a.title]))),
      () => undefined,
    );
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- load runs and approvals on mount and when the project changes
    void load();
  }, [load, refreshKey]);

  const active = runs?.some((r) => isActive(r.status)) ?? false;
  useEffect(() => {
    if (!active) return;
    const t = window.setInterval(() => void load(), 2500);
    return () => window.clearInterval(t);
  }, [active, load]);

  async function start(e: FormEvent) {
    e.preventDefault();
    if (!goal.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await agents.start(goal.trim(), null, projectId);
      setGoal("");
      await load();
    } catch (err) {
      if (err instanceof ApiError) setError(err);
    } finally {
      setBusy(false);
    }
  }

  async function saveResult(run: AgentRun) {
    if (!run.result) return;
    const path = `notes/${slugify(run.goal, "agent-result")}.md`;
    try {
      let target = path;
      try {
        await workspace.save(projectId, target, `# ${run.goal}\n\n${run.result}\n`, null, true);
      } catch (err) {
        if (!(err instanceof ApiError) || err.status !== 409) throw err;
        target = path.replace(/\.md$/, `-${run.id.slice(0, 6)}.md`);
        await workspace.save(projectId, target, `# ${run.goal}\n\n${run.result}\n`, null, true);
      }
      setSaved((s) => ({ ...s, [run.id]: target }));
      onFilesChanged();
      onOpenFile(target);
    } catch (err) {
      if (err instanceof ApiError) setError(err);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <form onSubmit={start} className="flex flex-col gap-2" aria-label="Ask the agents">
        <label htmlFor={goalId} className="text-[13px] font-medium text-ink-2">
          Ask the agents to work on this project
        </label>
        <textarea
          id={goalId}
          value={goal}
          onChange={(e) => setGoal(e.target.value)}
          rows={3}
          maxLength={2000}
          placeholder={EXAMPLES[0]}
          className="rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3 py-2 text-sm text-ink placeholder:text-muted focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft"
        />
        <div className="flex flex-wrap gap-1.5">
          {EXAMPLES.map((ex) => (
            <button
              key={ex}
              type="button"
              onClick={() => setGoal(ex)}
              className="rounded-full border border-border px-2.5 py-1 text-xs text-ink-2 hover:border-border-strong hover:text-ink"
            >
              {ex}
            </button>
          ))}
        </div>
        <p className="text-xs text-muted">
          Agents can read and edit files here on their own. Running a command or deleting a file waits for
          your approval below.
        </p>
        <Button type="submit" loading={busy} disabled={!goal.trim()} className="self-start">
          <Bot className="size-4" aria-hidden /> Start
        </Button>
      </form>

      {error && <Alert requestId={error.requestId}>{error.message}</Alert>}

      {pending.length > 0 && (
        <section aria-label="Waiting for your approval" className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold text-ink">Waiting for you</h3>
          {pending.map((a) => (
            <ApprovalCard
              key={a.id}
              approval={a}
              agentTitle={titles[a.agent] ?? a.agent}
              onDecided={() => void load()}
            />
          ))}
        </section>
      )}

      <section aria-label="Agent runs in this project" className="flex flex-col gap-2">
        <h3 className="text-sm font-semibold text-ink">Runs</h3>
        {runs?.length === 0 && <p className="text-sm text-muted">No agent runs in this project yet.</p>}
        {runs?.map((run) => {
          const status = RUN_STATUS[run.status];
          return (
            <article key={run.id} className="rounded-[var(--radius-md)] border border-border bg-surface p-3">
              <div className="flex items-start justify-between gap-2">
                <p className="text-sm font-medium text-ink">{run.goal}</p>
                <Badge tone={status.tone}>{status.label}</Badge>
              </div>
              {run.agents.length > 0 && (
                <p className="mt-1 text-xs text-muted">{run.agents.map((a) => titles[a] ?? a).join(" · ")}</p>
              )}
              {run.error && <p className="mt-2 text-xs text-danger">{run.error}</p>}
              {run.result && (
                <details className="mt-2">
                  <summary className="cursor-pointer text-xs text-accent">Result</summary>
                  <div className="mt-2 max-h-72 overflow-auto">
                    <Markdown text={run.result} />
                  </div>
                </details>
              )}
              <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
                <Link href={`/agents?run=${run.id}`} className="inline-flex items-center gap-1 text-ink-2 hover:text-ink">
                  <ExternalLink className="size-3.5" aria-hidden /> Steps and review
                </Link>
                {run.result && !saved[run.id] && run.status === "completed" && (
                  <button type="button" onClick={() => void saveResult(run)} className="inline-flex items-center gap-1 text-ink-2 hover:text-ink">
                    <FileDown className="size-3.5" aria-hidden /> Save result as a document
                  </button>
                )}
                {saved[run.id] && <span className="text-success">Saved to {saved[run.id]}</span>}
              </div>
            </article>
          );
        })}
      </section>
    </div>
  );
}
