"use client";

import { useId, useState } from "react";
import { ShieldAlert } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog } from "@/components/ui";
import { expiresIn, levelOf } from "@/components/agents/agent-utils";
import { ApiError, approvals, type Approval } from "@/lib/api";

const DONE_LABEL: Partial<Record<Approval["status"], string>> = {
  approved: "Approved: running it",
  executing: "Approved: running it",
  executed: "Approved and done",
  rejected: "Declined",
  expired: "Expired: nothing was done",
  failed: "Approved, but it failed",
  cancelled: "Cancelled with its run",
};

/**
 * One action an agent wants to take. L3 asks "are you sure"; L4 also needs the one-off code typed back,
 * so a money or external action is never a single click.
 */
export function ApprovalCard({
  approval,
  agentTitle,
  onDecided,
}: {
  approval: Approval;
  agentTitle: string;
  onDecided: (a: Approval) => void;
}) {
  const [dialog, setDialog] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const codeId = useId();
  const level = levelOf(approval.level);
  const pending = approval.status === "pending";

  async function decide(approve: boolean) {
    setBusy(true);
    setError(null);
    try {
      const res = approve ? await approvals.approve(approval.id, code || undefined) : await approvals.reject(approval.id);
      setDialog(false);
      onDecided(res);
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article
      aria-label={`Approval request: ${approval.summary}`}
      className="rounded-[var(--radius-md)] border border-warning/40 bg-warning/5 p-4"
    >
      <div className="flex flex-wrap items-center gap-2">
        <ShieldAlert className="size-4 text-warning" aria-hidden />
        <p className="font-medium text-ink">{approval.summary}</p>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
        <Badge tone={level.tone}>
          {level.short} · {level.label}
        </Badge>
        <span>
          Requested by the {agentTitle} · tool <code className="font-mono">{approval.tool}</code>
        </span>
        {pending && <span>· {expiresIn(approval)}</span>}
      </div>
      <details className="mt-2 text-xs text-ink-2">
        <summary className="cursor-pointer text-muted">Exact action</summary>
        <pre className="mt-1 overflow-x-auto rounded bg-surface-2 p-2 font-mono">{JSON.stringify(approval.arguments, null, 2)}</pre>
      </details>
      {error && (
        <div className="mt-3">
          <Alert requestId={error.problem.request_id}>{error.problem.detail}</Alert>
        </div>
      )}
      {pending ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button onClick={() => setDialog(true)}>Review and approve</Button>
          <Button variant="outline" loading={busy && !dialog} onClick={() => void decide(false)}>
            Decline
          </Button>
        </div>
      ) : (
        <p className="mt-3 text-sm text-ink-2" role="status">
          {DONE_LABEL[approval.status] ?? approval.status}
          {approval.status === "failed" && approval.result && typeof approval.result.error === "string"
            ? `: ${approval.result.error}`
            : ""}
        </p>
      )}

      {dialog && (
        <ConfirmDialog
          title={approval.needs_code ? "Confirm this money or external action" : "Approve this action?"}
          confirmLabel="Approve"
          busy={busy}
          confirmDisabled={approval.needs_code && code.trim().toUpperCase() !== approval.confirm_code}
          onCancel={() => {
            setDialog(false);
            setCode("");
          }}
          onConfirm={() => void decide(true)}
        >
          <p>{approval.summary}.</p>
          {approval.level >= 3 && <p className="mt-2">This cannot be undone.</p>}
          {approval.needs_code && approval.confirm_code && (
            <div className="mt-3">
              <label htmlFor={codeId} className="text-[13px] font-medium text-ink-2">
                Type <span className="font-mono font-semibold text-ink">{approval.confirm_code}</span> to confirm
              </label>
              <input
                id={codeId}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                autoComplete="off"
                spellCheck={false}
                className="mt-1 h-10 w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3 font-mono text-ink"
              />
            </div>
          )}
        </ConfirmDialog>
      )}
    </article>
  );
}
