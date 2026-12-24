"use client";

import { useState, type ReactNode } from "react";
import { History, Pencil, Plus, Trash2 } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, EmptyState, Panel, Skeleton } from "@/components/ui";
import { ApiError, memory, type Procedure, type ProcedureDetail } from "@/lib/api";
import { cn } from "@/lib/cn";
import { relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

const inputClass =
  "w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3 py-2 text-sm text-ink placeholder:text-muted " +
  "hover:border-border-strong focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";

/** One step per line; blank lines dropped. */
export function parseSteps(text: string): string[] {
  return text
    .split("\n")
    .map((s) => s.replace(/^\s*(?:\d+[.)]|[-*•])\s*/, "").trim())
    .filter(Boolean);
}

function ProcedureForm({
  initial,
  onSaved,
  onCancel,
}: {
  initial?: Procedure;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [steps, setSteps] = useState(initial?.steps.join("\n") ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const body = { name, description, steps: parseSteps(steps) };
    if (!body.steps.length) {
      setError(new ApiError({ type: "local", title: "Steps needed", status: 422, detail: "Add at least one step." }));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (initial) await memory.updateProcedure(initial.id, body);
      else await memory.createProcedure(body);
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" aria-label={initial ? "Edit procedure" : "Add a procedure"}>
      <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink-2">
        Name
        <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} placeholder="e.g. Weekly review" className={cn(inputClass, "h-10")} />
      </label>
      <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink-2">
        When to use it (optional)
        <input value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} placeholder="e.g. Every Friday afternoon" className={cn(inputClass, "h-10")} />
      </label>
      <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink-2">
        Steps, one per line
        <textarea value={steps} onChange={(e) => setSteps(e.target.value)} rows={5} required className={inputClass} placeholder={"Check the calendar\nList the week’s wins\nPlan next week"} />
      </label>
      <p className="text-xs text-muted">
        Procedures are instructions JARVIS follows when you ask; they never run on their own.
      </p>
      {error && <Alert requestId={error.problem.request_id}>{error.problem.detail}</Alert>}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" loading={busy}>
          {initial ? "Save changes" : "Save procedure"}
        </Button>
      </div>
    </form>
  );
}

function ProcedureHistory({ id }: { id: string }) {
  const d = useAsync<ProcedureDetail>(() => memory.procedure(id), [id]);
  if (d.status === "loading") return <Skeleton className="h-16" />;
  if (d.status === "error") return <Alert>{d.error.problem.detail}</Alert>;
  return (
    <ol className="flex flex-col gap-2 border-l border-border pl-3" aria-label="Version history">
      {d.data.versions.map((v) => (
        <li key={v.version} className="text-sm text-ink-2">
          <span className="font-mono text-[11px] text-muted">v{v.version}</span> {v.steps.length} steps ·{" "}
          <span className="text-[11px] text-muted">{relativeTime(v.created_at)}</span>
        </li>
      ))}
    </ol>
  );
}

export function ProceduresPanel({ onChange, icon }: { onChange: () => void; icon: ReactNode }) {
  const list = useAsync(() => memory.procedures(), []);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [history, setHistory] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<Procedure | null>(null);
  const [deleting, setDeleting] = useState(false);

  const refresh = async () => {
    await list.reload();
    onChange();
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex justify-between gap-3">
        <p className="max-w-2xl text-sm text-ink-2">
          Step-by-step ways you like things done. Agents look them up and follow them when a task matches.
        </p>
        {!adding && (
          <Button onClick={() => setAdding(true)}>
            <Plus className="size-4" aria-hidden /> Add procedure
          </Button>
        )}
      </div>
      {adding && (
        <Panel className="p-4">
          <ProcedureForm
            onCancel={() => setAdding(false)}
            onSaved={() => {
              setAdding(false);
              void refresh();
            }}
          />
        </Panel>
      )}
      {list.status === "loading" && <Skeleton className="h-24" />}
      {list.status === "error" && <Alert requestId={list.error.problem.request_id}>{list.error.problem.detail}</Alert>}
      {list.status === "ready" && list.data.length === 0 && !adding && (
        <EmptyState icon={icon} title="No procedures yet">
          For example “Weekly review: check the calendar, list wins, plan next week”.
        </EmptyState>
      )}
      {list.status === "ready" && list.data.length > 0 && (
        <ul className="flex flex-col gap-2">
          {list.data.map((p) =>
            editing === p.id ? (
              <li key={p.id} className="rounded-[var(--radius-md)] border border-accent/40 bg-surface p-4">
                <ProcedureForm
                  initial={p}
                  onCancel={() => setEditing(null)}
                  onSaved={() => {
                    setEditing(null);
                    void refresh();
                  }}
                />
              </li>
            ) : (
              <li key={p.id} className="rounded-[var(--radius-md)] border border-border bg-surface/60 p-4" aria-label={`Procedure: ${p.name}`}>
                <div className="flex flex-wrap items-start gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-ink">{p.name}</span>
                      {p.version > 1 && <Badge>v{p.version}</Badge>}
                    </div>
                    {p.description && <p className="mt-0.5 text-sm text-muted">{p.description}</p>}
                    <ol className="mt-2 list-decimal pl-5 text-sm text-ink-2">
                      {p.steps.map((s, i) => (
                        <li key={i}>{s}</li>
                      ))}
                    </ol>
                  </div>
                  <div className="flex items-center gap-1">
                    <Button variant="ghost" className="h-8 px-2" onClick={() => setEditing(p.id)} aria-label={`Edit ${p.name}`}>
                      <Pencil className="size-4" aria-hidden />
                    </Button>
                    {p.version > 1 && (
                      <Button
                        variant="ghost"
                        className="h-8 px-2"
                        aria-expanded={history === p.id}
                        onClick={() => setHistory((h) => (h === p.id ? null : p.id))}
                        aria-label={`History of ${p.name}`}
                      >
                        <History className="size-4" aria-hidden />
                      </Button>
                    )}
                    <Button variant="ghost" className="h-8 px-2 hover:text-danger" onClick={() => setToDelete(p)} aria-label={`Delete ${p.name}`}>
                      <Trash2 className="size-4" aria-hidden />
                    </Button>
                  </div>
                </div>
                {history === p.id && (
                  <div className="mt-3">
                    <ProcedureHistory id={p.id} />
                  </div>
                )}
              </li>
            ),
          )}
        </ul>
      )}
      {toDelete && (
        <ConfirmDialog
          title="Delete this procedure?"
          confirmLabel="Delete permanently"
          busy={deleting}
          onCancel={() => setToDelete(null)}
          onConfirm={async () => {
            setDeleting(true);
            try {
              await memory.removeProcedure(toDelete.id);
              setToDelete(null);
              await refresh();
            } finally {
              setDeleting(false);
            }
          }}
        >
          “{toDelete.name}” and its history will be erased. This cannot be undone.
        </ConfirmDialog>
      )}
    </div>
  );
}
