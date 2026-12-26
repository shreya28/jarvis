"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { CheckCircle2, Circle, CircleDot, FolderGit2, RotateCcw, XCircle } from "lucide-react";
import { Markdown } from "@/components/chat/markdown";
import { Alert, Badge, Button, ConfirmDialog, PageHeader, Panel, Skeleton } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  forge,
  isWorking,
  roleTitle,
  STATUS_LABEL,
  statusTone,
  stepState,
  WORKFLOW,
  type ForgeBuildDetail,
  type Milestone,
} from "@/lib/forge";
import { useAsync } from "@/lib/use-async";

const POLL_MS = 2000;

function time(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function Workflow({ build }: { build: ForgeBuildDetail }) {
  return (
    <ol className="flex flex-wrap gap-x-4 gap-y-2" aria-label="Workflow">
      {WORKFLOW.map((w) => {
        const state = stepState(build, w.stage);
        const Icon = state === "done" ? CheckCircle2 : state === "current" ? CircleDot : Circle;
        return (
          <li
            key={w.stage}
            className={`flex items-center gap-1.5 text-xs ${state === "current" ? "font-semibold text-accent" : state === "done" ? "text-ink-2" : "text-muted"}`}
            aria-current={state === "current" ? "step" : undefined}
          >
            <Icon className="size-3.5" aria-hidden />
            {w.label}
          </li>
        );
      })}
    </ol>
  );
}

function PlanReview({ build, onChanged }: { build: ForgeBuildDetail; onChanged: () => void }) {
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState<"approve" | "revise" | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  async function act(kind: "approve" | "revise") {
    setBusy(kind);
    setError(null);
    try {
      if (kind === "approve") await forge.approve(build.id, build.plan_hash ?? "");
      else await forge.revise(build.id, feedback.trim());
      setFeedback("");
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
    } finally {
      setBusy(null);
    }
  }

  return (
    <Panel className="border-warning/40">
      <h2 className="text-lg font-semibold text-ink">Review the plan</h2>
      <p className="mt-1 text-sm text-ink-2">
        {build.plan_source === "fallback"
          ? "The Architect could not produce a usable plan, so Forge proposes a single milestone. "
          : ""}
        Approving lets Forge&apos;s engineers create and edit files in this project and lets Forge run{" "}
        <code className="rounded bg-bg-elevated px-1">{build.test_command}</code> and local git. Nothing else, and
        they cannot delete files or run other commands.
      </p>
      <details className="mt-4 rounded-[var(--radius-md)] border border-border p-3">
        <summary className="cursor-pointer text-sm font-medium text-ink">Specification</summary>
        <div className="prose-sm mt-2 text-sm">
          <Markdown text={build.spec ?? ""} />
        </div>
      </details>
      <details className="mt-2 rounded-[var(--radius-md)] border border-border p-3">
        <summary className="cursor-pointer text-sm font-medium text-ink">Architecture</summary>
        <div className="mt-2 text-sm">
          <Markdown text={build.architecture ?? ""} />
        </div>
      </details>
      <h3 className="mt-4 text-sm font-semibold text-ink">Milestones</h3>
      <ol className="mt-2 space-y-2">
        {build.milestones.map((m) => (
          <li key={m.position} className="rounded-[var(--radius-md)] border border-border p-3 text-sm">
            <p className="font-medium text-ink">
              {m.position}. {m.title}
            </p>
            <p className="text-ink-2">{m.goal}</p>
            <p className="mt-1 text-xs text-muted">{m.roles.map(roleTitle).join(", ")}</p>
            <ul className="mt-1 list-disc pl-5 text-xs text-ink-2">
              {m.acceptance.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
      {error && (
        <div className="mt-3">
          <Alert requestId={error.requestId}>{error.message}</Alert>
        </div>
      )}
      <div className="mt-4 flex flex-col gap-3">
        <Button onClick={() => void act("approve")} loading={busy === "approve"} disabled={!build.plan_hash || busy !== null}>
          Approve plan and build
        </Button>
        <label htmlFor="forge-feedback" className="text-[13px] font-medium text-ink-2">
          Or ask for changes
        </label>
        <textarea
          id="forge-feedback"
          value={feedback}
          onChange={(e) => setFeedback(e.target.value)}
          rows={2}
          maxLength={4000}
          placeholder="e.g. Also support Kelvin"
          className="w-full resize-y rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3 py-2 text-sm text-ink placeholder:text-muted"
        />
        <Button
          variant="outline"
          onClick={() => void act("revise")}
          loading={busy === "revise"}
          disabled={feedback.trim().length < 3 || busy !== null}
        >
          Revise the plan
        </Button>
      </div>
    </Panel>
  );
}

function MilestoneCard({ m }: { m: Milestone }) {
  const tone = m.status === "done" ? "success" : m.status === "failed" ? "danger" : m.status === "in_progress" ? "accent" : "neutral";
  const label = { pending: "Not started", in_progress: "In progress", done: "Complete", failed: "Failed" }[m.status];
  return (
    <li className="rounded-[var(--radius-md)] border border-border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-ink">
          {m.position}. {m.title}
        </p>
        <Badge tone={tone}>{label}</Badge>
      </div>
      <p className="mt-1 text-sm text-ink-2">{m.goal}</p>
      {m.history.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs" aria-label={`Test runs for milestone ${m.position}`}>
          {m.history.map((h) => (
            <li key={`${h.round}-${h.command_id}`} className="flex items-start gap-1.5">
              {h.tests_ok ? (
                <CheckCircle2 className="mt-0.5 size-3.5 shrink-0 text-success" aria-hidden />
              ) : (
                <XCircle className="mt-0.5 size-3.5 shrink-0 text-danger" aria-hidden />
              )}
              <span className="text-ink-2">
                Round {h.round}: <code>{h.command}</code> {h.status} ({h.outcome})
                {h.review && ` · reviewer ${h.review.approved ? "approved" : "asked for changes"}`}
              </span>
            </li>
          ))}
        </ul>
      )}
      {m.report && (
        <details className="mt-3 rounded-[var(--radius-md)] border border-border p-3">
          <summary className="cursor-pointer text-sm font-medium text-ink">
            Checkpoint report{m.commit ? ` · commit ${m.commit.slice(0, 8)}` : ""}
          </summary>
          <dl className="mt-2 grid gap-2 text-xs text-ink-2">
            <div>
              <dt className="font-medium text-ink">Completion status</dt>
              <dd>{m.report.status}</dd>
            </div>
            <div>
              <dt className="font-medium text-ink">Files changed</dt>
              <dd>{m.report.files.map((f) => f.path).join(", ") || "None"}</dd>
            </div>
            <div>
              <dt className="font-medium text-ink">Test results</dt>
              <dd>{m.report.final_result}</dd>
            </div>
            <div>
              <dt className="font-medium text-ink">Errors discovered</dt>
              <dd>{m.report.errors_found.length ? m.report.errors_found.join(" · ") : "None"}</dd>
            </div>
            <div>
              <dt className="font-medium text-ink">Errors resolved</dt>
              <dd>{m.report.errors_resolved.length ? m.report.errors_resolved.join(" · ") : "None"}</dd>
            </div>
            <div>
              <dt className="font-medium text-ink">Remaining issues</dt>
              <dd>{m.report.remaining.length ? m.report.remaining.join(" · ") : "None"}</dd>
            </div>
            <div>
              <dt className="font-medium text-ink">Acceptance criteria</dt>
              <dd>
                <ul>
                  {m.report.acceptance.map((c) => (
                    <li key={c.criterion}>
                      {c.met ? "✓" : "✗"} {c.criterion}
                    </li>
                  ))}
                </ul>
              </dd>
            </div>
          </dl>
        </details>
      )}
    </li>
  );
}

export function ForgeBuildView() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const build = useAsync(() => forge.build(id), [id]);
  const data = build.status === "ready" ? build.data : null;
  const working = data ? isWorking(data.status) : false;
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    if (!working) return;
    const t = window.setInterval(() => void build.reload(), POLL_MS);
    return () => window.clearInterval(t);
  }, [working, build]);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      await build.reload();
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
    } finally {
      setBusy(false);
      setConfirmCancel(false);
    }
  }

  if (build.status === "loading") {
    return (
      <div className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-8">
        <Skeleton className="h-40" />
      </div>
    );
  }
  if (!data) {
    return (
      <div className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-8">
        <Alert requestId={build.error?.requestId}>{build.error?.message}</Alert>
      </div>
    );
  }
  const finished = ["completed", "failed", "cancelled"].includes(data.status);

  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-8">
      <PageHeader
        title={data.title}
        description={data.requirements}
        actions={
          <div className="flex flex-wrap gap-2">
            <Link
              href={`/workspace/${data.project_id}`}
              className="inline-flex items-center gap-1.5 rounded-[var(--radius-md)] border border-border px-3 py-1.5 text-sm text-ink hover:bg-surface-hover"
            >
              <FolderGit2 className="size-4" aria-hidden /> Open project
            </Link>
            {!finished && (
              <Button variant="ghost" onClick={() => setConfirmCancel(true)}>
                Cancel build
              </Button>
            )}
          </div>
        }
      />
      <div className="mb-6 flex flex-wrap items-center gap-3" role="status" aria-label="Build status">
        <Badge tone={statusTone(data.status)}>{STATUS_LABEL[data.status]}</Badge>
        {data.milestones_total > 0 && (
          <span className="text-sm text-ink-2">
            {data.milestones_done} of {data.milestones_total} milestones complete
          </span>
        )}
        {data.resumed_count > 0 && <span className="text-xs text-muted">Resumed after an interruption</span>}
      </div>
      <Panel className="mb-6 p-4">
        <Workflow build={data} />
      </Panel>

      {error && (
        <div className="mb-4">
          <Alert requestId={error.requestId}>{error.message}</Alert>
        </div>
      )}
      {data.status === "needs_attention" && (
        <div className="mb-6 flex flex-col gap-3">
          <Alert>{data.error}</Alert>
          <div>
            <Button onClick={() => void run(() => forge.retry(data.id))} loading={busy}>
              <RotateCcw className="size-4" aria-hidden /> Retry
            </Button>
          </div>
        </div>
      )}
      {data.status === "completed" && data.summary && (
        <Panel className="mb-6 border-success/40">
          <p className="text-sm text-ink">{data.summary}</p>
          <p className="mt-1 text-xs text-muted">
            Reports are in the project under <code>forge/</code>; <code>HANDOFF.md</code> lets any developer or coding
            tool continue from the folder.
          </p>
        </Panel>
      )}

      {data.status === "awaiting_approval" && (
        <div className="mb-6">
          <PlanReview build={data} onChanged={() => void build.reload()} />
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)]">
        <section aria-labelledby="ms">
          <h2 id="ms" className="mb-3 text-sm font-semibold text-ink">
            Milestones
          </h2>
          {data.milestones.length === 0 ? (
            <p className="text-sm text-muted">The Architect is still planning.</p>
          ) : (
            <ol className="space-y-3">
              {data.milestones.map((m) => (
                <MilestoneCard key={m.position} m={m} />
              ))}
            </ol>
          )}
          {data.security && (
            <div className="mt-6">
              <h2 className="mb-2 text-sm font-semibold text-ink">Security review</h2>
              <p className="text-sm text-ink-2">{data.security.summary}</p>
              <ul className="mt-1 list-disc pl-5 text-sm text-ink-2">
                {data.security.findings.map((f, i) => (
                  <li key={i}>
                    <strong>{f.severity}</strong> {f.file}: {f.issue}
                  </li>
                ))}
              </ul>
              <p className="mt-1 text-xs text-muted">A model&apos;s review: check findings before relying on them.</p>
            </div>
          )}
        </section>
        <section aria-labelledby="tl">
          <h2 id="tl" className="mb-3 text-sm font-semibold text-ink">
            What the agents are doing
          </h2>
          <ol className="space-y-2" aria-label="Forge timeline">
            {data.events.map((e) => (
              <li key={e.id} className="rounded-[var(--radius-md)] border border-border px-3 py-2 text-xs">
                <p className="text-ink">{e.title}</p>
                <p className="mt-0.5 text-muted">
                  {time(e.created_at)}
                  {e.milestone ? ` · milestone ${e.milestone}` : ""}
                  {Array.isArray(e.detail.tool_calls) && e.detail.tool_calls.length > 0
                    ? ` · ${e.detail.tool_calls.length} tool call(s)`
                    : ""}
                </p>
              </li>
            ))}
          </ol>
        </section>
      </div>

      {confirmCancel && (
        <ConfirmDialog
          title="Cancel this build?"
          confirmLabel="Cancel build"
          busy={busy}
          onCancel={() => setConfirmCancel(false)}
          onConfirm={() => void run(() => forge.cancel(data.id))}
        >
          Forge stops after the step it is on. Files already written stay in the project.
        </ConfirmDialog>
      )}
    </div>
  );
}
