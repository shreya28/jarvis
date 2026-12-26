"use client";

import { useCallback, useEffect, useState } from "react";
import { Bot, FileClock, SquareTerminal } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { actorLabel, STATUS_LABEL, workspace, type Diff, type TimelineItem } from "@/lib/workspace";

const OPERATION: Record<string, string> = {
  created: "created",
  edited: "edited",
  deleted: "deleted",
  renamed: "renamed",
  restored: "restored",
};

function time(iso: string): string {
  return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/** One coloured line per diff row, so additions and removals are readable without colour too (+/-). */
function DiffView({ diff }: { diff: Diff }) {
  return (
    <pre
      tabIndex={0}
      aria-label={`Changes in ${diff.path} version ${diff.version}`}
      className="max-h-72 overflow-auto rounded-[var(--radius-md)] border border-border bg-bg p-2 font-mono text-[11.5px] leading-relaxed"
    >
      {diff.diff
        ? diff.diff.split("\n").map((line, i) => (
            <span
              key={i}
              className={
                line.startsWith("+") && !line.startsWith("+++")
                  ? "block text-success"
                  : line.startsWith("-") && !line.startsWith("---")
                    ? "block text-danger"
                    : line.startsWith("@@")
                      ? "block text-accent"
                      : "block text-ink-2"
              }
            >
              {line || " "}
            </span>
          ))
        : "No changes in the text."}
    </pre>
  );
}

/**
 * Everything that happened in the project, newest first: who changed which file (you, an agent, a command
 * or an edit outside JARVIS), commands that ran and agent runs. Any version can be compared or restored.
 */
export function TimelinePanel({
  projectId,
  refreshKey,
  onRestored,
}: {
  projectId: string;
  refreshKey: number;
  onRestored: (path: string) => void;
}) {
  const [items, setItems] = useState<TimelineItem[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [diff, setDiff] = useState<Diff | null>(null);
  const [restore, setRestore] = useState<{ path: string; version: number } | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setItems((await workspace.timeline(projectId)).items);
    } catch (err) {
      if (err instanceof ApiError) setError(err);
    }
  }, [projectId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reload when the project changes
    void load();
  }, [load, refreshKey]);

  async function showDiff(path: string, version: number) {
    const key = `${path}@${version}`;
    if (open === key) {
      setOpen(null);
      return;
    }
    setOpen(key);
    setDiff(null);
    try {
      setDiff(await workspace.diff(projectId, path, version));
    } catch (err) {
      if (err instanceof ApiError) setError(err);
    }
  }

  async function doRestore() {
    if (!restore) return;
    setBusy(true);
    try {
      await workspace.restore(projectId, restore.path, restore.version);
      onRestored(restore.path);
      setRestore(null);
      await load();
    } catch (err) {
      if (err instanceof ApiError) setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      {error && <Alert requestId={error.requestId}>{error.message}</Alert>}
      {items?.length === 0 && <p className="text-sm text-muted">Nothing has happened in this project yet.</p>}
      <ol className="flex flex-col gap-1.5" aria-label="Project timeline">
        {items?.map((item) => {
          if (item.kind === "file") {
            const key = `${item.path}@${item.version}`;
            return (
              <li key={`f-${key}`} className="rounded-[var(--radius-md)] border border-border bg-surface p-2.5 text-sm">
                <div className="flex items-start gap-2">
                  <FileClock className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
                  <div className="min-w-0 flex-1">
                    <p className="text-ink">
                      <span className="font-medium">{actorLabel(item.actor)}</span> {OPERATION[item.operation]}{" "}
                      <code className="font-mono text-[12.5px] break-all">{item.path}</code>{" "}
                      <span className="text-muted">v{item.version}</span>
                    </p>
                    {item.note && <p className="text-xs text-muted">{item.note}</p>}
                    <p className="text-xs text-muted">{time(item.at)}</p>
                    <div className="mt-1 flex gap-3 text-xs">
                      <button type="button" className="text-accent hover:underline" aria-expanded={open === key} onClick={() => void showDiff(item.path, item.version)}>
                        {open === key ? "Hide changes" : "Show changes"}
                      </button>
                      {item.operation !== "deleted" && (
                        <button type="button" className="text-ink-2 hover:text-ink" onClick={() => setRestore({ path: item.path, version: item.version })}>
                          Restore this version
                        </button>
                      )}
                    </div>
                    {open === key && <div className="mt-2">{diff ? <DiffView diff={diff} /> : <p className="text-xs text-muted">Loading…</p>}</div>}
                  </div>
                </div>
              </li>
            );
          }
          if (item.kind === "command") {
            return (
              <li key={`c-${item.id}`} className="flex items-start gap-2 rounded-[var(--radius-md)] border border-border bg-surface p-2.5 text-sm">
                <SquareTerminal className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
                <div className="min-w-0 flex-1">
                  <p className="text-ink">
                    <span className="font-medium">{actorLabel(item.actor)}</span> ran{" "}
                    <code className="font-mono text-[12.5px] break-all">{item.command}</code>
                  </p>
                  <p className="text-xs text-muted">{time(item.at)}</p>
                </div>
                <Badge tone={item.status === "succeeded" ? "success" : item.status === "running" ? "accent" : "warning"}>
                  {STATUS_LABEL[item.status]}
                </Badge>
              </li>
            );
          }
          return (
            <li key={`r-${item.id}`} className="flex items-start gap-2 rounded-[var(--radius-md)] border border-accent/30 bg-accent-soft/40 p-2.5 text-sm">
              <Bot className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="text-ink">
                  Agent run: <span className="font-medium">{item.goal}</span>
                </p>
                <p className="text-xs text-muted">
                  {time(item.at)} · {item.status.replace("_", " ")}
                </p>
              </div>
            </li>
          );
        })}
      </ol>
      {items && items.length > 0 && (
        <Button variant="ghost" onClick={() => void load()} className="self-start">
          Refresh
        </Button>
      )}
      {restore && (
        <ConfirmDialog
          title="Restore this version?"
          confirmLabel="Restore"
          busy={busy}
          onCancel={() => setRestore(null)}
          onConfirm={() => void doRestore()}
        >
          {restore.path} goes back to version {restore.version}. The current text is kept as an earlier
          version, so you can undo this from the timeline.
        </ConfirmDialog>
      )}
    </div>
  );
}
