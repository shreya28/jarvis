"use client";

import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Bot, CircleCheck, CircleX, GitBranch, Inbox, Play, Square, Wrench } from "lucide-react";
import { Alert, Badge, Button, EmptyState, PageHeader, Panel, Segmented, Skeleton, Switch } from "@/components/ui";
import { Markdown } from "@/components/chat/markdown";
import { ApprovalCard } from "@/components/agents/approval-card";
import {
  AGENT_STATUS,
  handledByLabel,
  isActive,
  levelOf,
  RUN_STATUS,
  runSummary,
  STEP_STATUS,
  stepDuration,
  waves,
} from "@/components/agents/agent-utils";
import { agents, ApiError, approvals, settings, type Agent, type AgentRunDetail, type AgentStep } from "@/lib/api";
import { useNotifications } from "@/lib/notifications-context";
import { useAsync } from "@/lib/use-async";

type Tab = "runs" | "approvals" | "registry";
const POLL_MS = 1500;

function useTitles(list: Agent[] | null): Record<string, string> {
  return useMemo(() => Object.fromEntries((list ?? []).map((a) => [a.name, a.title])), [list]);
}

// ------------------------------------------------------------------------------------------ registry

function RegistryPanel({ list }: { list: Agent[] }) {
  return (
    <ul className="grid gap-3 md:grid-cols-2" aria-label="Agents">
      {list.map((a) => {
        const st = AGENT_STATUS[a.status];
        return (
          <li key={a.name} aria-label={a.title}>
            <Panel className="h-full p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-medium text-ink">{a.title}</h2>
                <div className="flex gap-1.5">
                  <Badge tone={st.tone}>{st.label}</Badge>
                  <Badge tone={levelOf(a.max_level).tone}>up to {levelOf(a.max_level).short}</Badge>
                </div>
              </div>
              <p className="mt-1 text-sm text-ink-2">{a.description}</p>
              {a.note && <p className="mt-1 text-xs text-muted">{a.note}</p>}
              {a.tools.length > 0 ? (
                <ul className="mt-3 flex flex-wrap gap-1.5" aria-label={`${a.title} tools`}>
                  {a.tools.map((t) => (
                    <li key={t.name}>
                      <span
                        title={t.blocked ?? t.description}
                        className={
                          t.available
                            ? "inline-flex items-center gap-1 rounded-full border border-border-strong px-2 py-0.5 font-mono text-[11px] text-ink-2"
                            : "inline-flex items-center gap-1 rounded-full border border-dashed border-border-strong px-2 py-0.5 font-mono text-[11px] text-muted line-through"
                        }
                      >
                        {t.name} · {levelOf(t.level).short}
                        {!t.available && <span className="sr-only"> (not available: {t.blocked})</span>}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-3 text-xs text-muted">No tools: reviews and writes only.</p>
              )}
            </Panel>
          </li>
        );
      })}
    </ul>
  );
}

// ------------------------------------------------------------------------------------------- a step

function StepCard({ step, titles }: { step: AgentStep; titles: Record<string, string> }) {
  const st = STEP_STATUS[step.status];
  const dur = stepDuration(step);
  return (
    <li aria-label={`Step ${step.key}: ${handledByLabel(step, titles)}`} className="rounded-[var(--radius-md)] border border-border bg-bg-elevated p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium text-ink">
          <span className="mr-1.5 font-mono text-xs text-muted">{step.key}</span>
          {handledByLabel(step, titles)}
        </p>
        <Badge tone={st.tone}>{st.label}</Badge>
      </div>
      <p className="mt-1 text-[13px] text-ink-2">{step.task}</p>
      {step.depends_on.length > 0 && (
        <p className="mt-1 text-xs text-muted">Uses results from {step.depends_on.join(", ")}</p>
      )}
      {step.handled_by && step.handled_by !== step.agent && (
        <p className="mt-1 text-xs text-warning">
          The {titles[step.agent] ?? step.agent} failed after retries; the {titles[step.handled_by] ?? step.handled_by} took over.
        </p>
      )}
      {step.output?.summary && <p className="mt-2 text-sm text-ink">{step.output.summary}</p>}
      {step.output?.result && step.output.result !== step.output.summary && (
        <details className="mt-1">
          <summary className="cursor-pointer text-xs text-muted">Full result</summary>
          <div className="mt-1">
            <Markdown text={step.output.result} />
          </div>
        </details>
      )}
      {step.tool_calls.length > 0 && (
        <ul className="mt-2 space-y-1" aria-label={`Tool calls in ${step.key}`}>
          {step.tool_calls.map((c, i) => (
            <li key={i} className="flex flex-wrap items-center gap-1.5 text-xs text-ink-2">
              <Wrench className="size-3 text-muted" aria-hidden />
              <code className="font-mono">{c.tool}</code>
              <Badge tone={levelOf(c.level).tone}>{levelOf(c.level).short}</Badge>
              {c.decision === "allow" && (c.ok ? <Badge tone="success">ran</Badge> : <Badge tone="danger">failed</Badge>)}
              {c.decision === "approval" && <Badge tone="warning">needs approval</Badge>}
              {c.decision === "deny" && <Badge tone="danger">refused</Badge>}
              {c.decision === "deny" && <span className="text-muted">{c.reason}</span>}
            </li>
          ))}
        </ul>
      )}
      {step.error && <p className="mt-2 text-xs text-danger">{step.error}</p>}
      <p className="mt-2 text-[11px] text-muted">
        {step.attempts > 0 && `${step.attempts} attempt${step.attempts === 1 ? "" : "s"}`}
        {dur && ` · ${dur}`}
        {step.model_ref && ` · ${step.model_ref}`}
      </p>
    </li>
  );
}

// ------------------------------------------------------------------------------------------ a run

function RunDetailPanel({
  runId,
  titles,
  onChanged,
}: {
  runId: string;
  titles: Record<string, string>;
  onChanged: () => void;
}) {
  const run = useAsync<AgentRunDetail>(() => agents.run(runId), [runId]);
  const { refresh } = useNotifications();
  const data = run.status === "ready" ? run.data : null;
  // Poll fast while agents work; slower while waiting for you (the run resumes in the background after a
  // decision, possibly from another tab or the inbox); stop once it has finished.
  const finished = data ? ["completed", "failed", "cancelled"].includes(data.status) : false;
  const interval = data && isActive(data.status) ? POLL_MS : POLL_MS * 2;
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    if (!data || finished) return;
    const id = window.setInterval(() => void run.reload(), interval);
    return () => window.clearInterval(id);
  }, [data, finished, interval, run]);

  const prevStatus = data?.status;
  useEffect(() => {
    if (prevStatus && !isActive(prevStatus)) {
      onChanged();
      void refresh();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when the status changes
  }, [prevStatus]);

  if (run.status === "loading") return <Skeleton className="h-64" />;
  if (run.status === "error") return <Alert requestId={run.error.problem.request_id}>{run.error.problem.detail}</Alert>;
  const r = run.data;
  const byKey = Object.fromEntries(r.steps.map((s) => [s.key, s]));
  const groups = waves(r.steps);
  const st = RUN_STATUS[r.status];
  const canCancel = isActive(r.status) || r.status === "waiting_approval";

  return (
    <section aria-label="Run details" className="space-y-4">
      <Panel className="p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 className="text-base font-medium text-ink">{r.goal}</h2>
            <p className="mt-1 text-xs text-muted">
              {r.plan_source === "model" && "Planned by the Core Agent."}
              {r.plan_source === "fallback" && "The model's plan was unusable, so agents were picked by keywords."}
              {r.resumed_count > 0 &&
                ` Resumed ${r.resumed_count === 1 ? "once" : `${r.resumed_count} times`} after an interruption, without repeating finished work.`}
              {" "}
              {new Date(r.created_at).toLocaleString("en-IN")}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Badge tone={st.tone}>
              <span role="status">{st.label}</span>
            </Badge>
            {canCancel && (
              <Button
                variant="outline"
                loading={cancelling}
                onClick={async () => {
                  setCancelling(true);
                  try {
                    await agents.cancel(r.id);
                    await run.reload();
                    onChanged();
                    void refresh();
                  } finally {
                    setCancelling(false);
                  }
                }}
              >
                <Square className="size-3.5" aria-hidden /> Stop
              </Button>
            )}
          </div>
        </div>
      </Panel>

      {r.approvals.length > 0 && (
        <div className="space-y-2">
          {r.approvals.map((a) => (
            <ApprovalCard
              key={a.id}
              approval={a}
              agentTitle={titles[a.agent] ?? a.agent}
              onDecided={() => {
                void run.reload();
                void refresh();
                onChanged();
              }}
            />
          ))}
        </div>
      )}

      {r.status === "planning" && r.steps.length === 0 && (
        <p className="text-sm text-ink-2" role="status">
          The Core Agent is planning which agents to use…
        </p>
      )}
      {groups.map((keys, i) => (
        <div key={i}>
          <h3 className="mb-2 flex items-center gap-1.5 text-xs font-medium tracking-wide text-muted uppercase">
            <GitBranch className="size-3.5" aria-hidden />
            Stage {i + 1}
            {keys.length > 1 && ` · ${keys.length} agents in parallel`}
          </h3>
          <ol className="grid gap-2 md:grid-cols-2">
            {keys.map((k) => (
              <StepCard key={k} step={byKey[k]} titles={titles} />
            ))}
          </ol>
        </div>
      ))}

      {r.review && (
        <Panel className="p-4">
          <h3 className="text-sm font-medium text-ink">Review</h3>
          {Object.entries(r.review).map(([who, v]) => (
            <div key={who} className="mt-2 text-sm text-ink-2">
              <p className="flex items-center gap-1.5">
                {v.approved === true && <CircleCheck className="size-4 text-success" aria-hidden />}
                {v.approved === false && <CircleX className="size-4 text-danger" aria-hidden />}
                <span>
                  {titles[who] ?? who} checked {v.steps.join(", ")}:{" "}
                  {v.approved === true ? "approved" : v.approved === false ? "found problems" : "review unavailable"}
                </span>
              </p>
              {v.notes && <p className="mt-1 text-xs">{v.notes}</p>}
              {v.issues.length > 0 && (
                <ul className="mt-1 list-disc pl-5 text-xs">
                  {v.issues.map((x, i) => (
                    <li key={i}>{x}</li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </Panel>
      )}

      {r.result && (
        <Panel className="p-4">
          <h3 className="mb-2 text-sm font-medium text-ink">Result</h3>
          <Markdown text={r.result} />
        </Panel>
      )}
      {r.error && <p className="text-xs text-danger">{r.error}</p>}
    </section>
  );
}

// -------------------------------------------------------------------------------------- runs panel

function RunsPanel({ titles }: { titles: Record<string, string> }) {
  const router = useRouter();
  const params = useSearchParams();
  const selected = params.get("run");
  const runs = useAsync(() => agents.runs(), []);
  const prefs = useAsync(() => settings.get(), []);
  const [goal, setGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const anyActive = runs.status === "ready" && runs.data.items.some((r) => isActive(r.status));

  useEffect(() => {
    if (!anyActive) return;
    const id = window.setInterval(() => void runs.reload(), POLL_MS * 2);
    return () => window.clearInterval(id);
  }, [anyActive, runs]);

  const select = (id: string) => router.replace(`/agents?run=${id}`, { scroll: false });

  async function onStart(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const run = await agents.start(goal.trim());
      setGoal("");
      await runs.reload();
      select(run.id);
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
    } finally {
      setBusy(false);
    }
  }

  const current = selected ?? (runs.status === "ready" ? runs.data.items[0]?.id : undefined);

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
      <div className="space-y-4">
        <Panel className="p-4">
          <form onSubmit={onStart} className="space-y-3">
            <label htmlFor="agent-goal" className="text-[13px] font-medium text-ink-2">
              What should the agents do?
            </label>
            <textarea
              id="agent-goal"
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              rows={3}
              maxLength={2000}
              placeholder="e.g. Plan my workouts for next week and remember I prefer mornings"
              className="w-full resize-y rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3 py-2 text-sm text-ink placeholder:text-muted"
            />
            {error && <Alert requestId={error.problem.request_id}>{error.problem.detail}</Alert>}
            <Button type="submit" loading={busy} disabled={goal.trim().length < 3}>
              <Play className="size-4" aria-hidden /> Start
            </Button>
          </form>
          {prefs.status === "ready" && (
            <div className="mt-4 border-t border-border pt-4">
              <Switch
                label="Allow reversible changes without asking"
                description="Saving a memory or a reminder (L2). Deleting (L3) and money or external actions (L4) always ask."
                checked={prefs.data.agents_auto_reversible}
                onChange={async (v) => prefs.setData(await settings.patch({ agents_auto_reversible: v }))}
              />
            </div>
          )}
        </Panel>

        <section aria-label="Recent runs">
          <h2 className="mb-2 text-sm font-medium text-ink-2">Recent runs</h2>
          {runs.status === "loading" && <Skeleton className="h-24" />}
          {runs.status === "error" && <Alert requestId={runs.error.problem.request_id}>{runs.error.problem.detail}</Alert>}
          {runs.status === "ready" && runs.data.items.length === 0 && (
            <p className="text-sm text-muted">No runs yet.</p>
          )}
          {runs.status === "ready" && runs.data.items.length > 0 && (
            <ul className="space-y-1.5">
              {runs.data.items.map((r) => (
                <li key={r.id}>
                  <button
                    type="button"
                    onClick={() => select(r.id)}
                    aria-current={r.id === current ? "true" : undefined}
                    className={
                      "w-full rounded-[var(--radius-md)] border px-3 py-2 text-left text-sm transition-colors " +
                      (r.id === current ? "border-accent ring-1 ring-accent/40" : "border-border hover:bg-surface-hover")
                    }
                  >
                    <span className="line-clamp-2 text-ink">{r.goal}</span>
                    <span className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                      <Badge tone={RUN_STATUS[r.status].tone}>{RUN_STATUS[r.status].label}</Badge>
                      {runSummary(r, titles)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <div>
        {current ? (
          <RunDetailPanel key={current} runId={current} titles={titles} onChanged={() => void runs.reload()} />
        ) : (
          <EmptyState icon={<Bot className="size-6" aria-hidden />} title="Give the agents a goal">
            The Core Agent splits it into steps for specialised agents. Independent steps run in parallel, every result is
            reviewed by the QA Agent, and anything destructive waits for your approval.
          </EmptyState>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------------- approvals inbox

function ApprovalsPanel({ titles }: { titles: Record<string, string> }) {
  const list = useAsync(() => approvals.list("all"), []);
  const { refresh } = useNotifications();
  if (list.status === "loading") return <Skeleton className="h-32" />;
  if (list.status === "error") return <Alert requestId={list.error.problem.request_id}>{list.error.problem.detail}</Alert>;
  const pending = list.data.items.filter((a) => a.status === "pending");
  const decided = list.data.items.filter((a) => a.status !== "pending");
  return (
    <div className="space-y-6">
      <section aria-label="Waiting for your approval" className="space-y-2">
        {pending.length === 0 ? (
          <EmptyState icon={<Inbox className="size-6" aria-hidden />} title="Nothing is waiting for you">
            When an agent wants to delete something, or anything involving money or sending outside JARVIS, it appears
            here first. Nothing like that runs without you.
          </EmptyState>
        ) : (
          pending.map((a) => (
            <ApprovalCard
              key={a.id}
              approval={a}
              agentTitle={titles[a.agent] ?? a.agent}
              onDecided={() => {
                void list.reload();
                void refresh();
              }}
            />
          ))
        )}
      </section>
      {decided.length > 0 && (
        <section aria-label="Earlier decisions">
          <h2 className="mb-2 text-sm font-medium text-ink-2">Earlier</h2>
          <ul className="space-y-1.5">
            {decided.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-2 text-sm text-ink-2">
                <Badge tone={levelOf(a.level).tone}>{levelOf(a.level).short}</Badge>
                <span>{a.summary}</span>
                <span className="text-xs text-muted">· {a.status}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

// -------------------------------------------------------------------------------------------- page

export function AgentsView() {
  const [tab, setTab] = useState<Tab>("runs");
  const registry = useAsync(() => agents.list(), []);
  const titles = useTitles(registry.status === "ready" ? registry.data : null);
  const { pendingApprovals } = useNotifications();

  return (
    <>
      <PageHeader
        title="Agents"
        description="Fifteen specialised agents that plan and carry out multi-step work. Every tool call goes through one permission gateway; destructive, money and external actions wait for you."
      />
      <div className="mb-5 overflow-x-auto">
        <Segmented<Tab>
          label="Agent sections"
          value={tab}
          onChange={setTab}
          options={[
            { value: "runs", label: "Runs" },
            { value: "approvals", label: pendingApprovals ? `Approvals (${pendingApprovals})` : "Approvals" },
            { value: "registry", label: "All agents" },
          ]}
        />
      </div>
      {registry.status === "error" && <Alert requestId={registry.error.problem.request_id}>{registry.error.problem.detail}</Alert>}
      {tab === "runs" && <RunsPanel titles={titles} />}
      {tab === "approvals" && <ApprovalsPanel titles={titles} />}
      {tab === "registry" &&
        (registry.status === "ready" ? <RegistryPanel list={registry.data} /> : <Skeleton className="h-64" />)}
    </>
  );
}
