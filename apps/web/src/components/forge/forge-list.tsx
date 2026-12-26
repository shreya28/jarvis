"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Hammer, Plus } from "lucide-react";
import { Alert, Badge, Button, EmptyState, PageHeader, Panel, Skeleton, TextField } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { forge, STATUS_LABEL, statusTone } from "@/lib/forge";
import { useAsync } from "@/lib/use-async";

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function ForgeList() {
  const router = useRouter();
  const list = useAsync(() => forge.builds(), []);
  const roles = useAsync(() => forge.roles(), []);
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState("");
  const [requirements, setRequirements] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  async function create(e: FormEvent) {
    e.preventDefault();
    if (requirements.trim().length < 10) return;
    setBusy(true);
    setError(null);
    try {
      const b = await forge.start(requirements.trim(), title.trim());
      router.push(`/forge/${b.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-8">
      <PageHeader
        title="Forge"
        description="Describe software and Forge's role agents plan it, build it milestone by milestone, run the real tests, review and fix until they pass. You approve the plan first."
        actions={
          !creating && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="size-4" aria-hidden /> New build
            </Button>
          )
        }
      />

      {creating && (
        <Panel className="mb-8">
          <form onSubmit={create} className="flex flex-col gap-5" aria-label="New build">
            <h2 className="text-lg font-semibold text-ink">New build</h2>
            <TextField label="Name (optional)" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} />
            <div className="flex flex-col gap-1.5">
              <label htmlFor="forge-req" className="text-[13px] font-medium text-ink-2">
                What should Forge build?
              </label>
              <textarea
                id="forge-req"
                value={requirements}
                onChange={(e) => setRequirements(e.target.value)}
                rows={6}
                maxLength={8000}
                required
                placeholder="e.g. A Python library that converts temperatures between Celsius and Fahrenheit, with a command line."
                className="w-full resize-y rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3 py-2 text-sm text-ink placeholder:text-muted"
              />
              <p className="text-xs text-muted">
                Forge creates a new workspace project for it. Python projects are tested end to end; Node tests can
                run too. Android, iOS and desktop builds cannot be verified on this PC.
              </p>
            </div>
            {error && <Alert requestId={error.requestId}>{error.message}</Alert>}
            <div className="flex gap-2">
              <Button type="submit" loading={busy} disabled={requirements.trim().length < 10}>
                Start planning
              </Button>
              <Button type="button" variant="ghost" onClick={() => setCreating(false)}>
                Cancel
              </Button>
            </div>
          </form>
        </Panel>
      )}

      {list.status === "loading" && <Skeleton className="h-24" />}
      {list.status === "error" && <Alert requestId={list.error?.requestId}>{list.error?.message}</Alert>}
      {list.status === "ready" && list.data.length === 0 && !creating && (
        <EmptyState
          icon={<Hammer className="size-8" aria-hidden />}
          title="No builds yet"
          action={<Button onClick={() => setCreating(true)}>Start your first build</Button>}
        >
          Forge turns requirements into a specification, an architecture and milestones. After you approve the
          plan, engineers write the code, Forge runs the tests, a reviewer checks each milestone, and every
          milestone ends with a report and a git commit.
        </EmptyState>
      )}
      {list.status === "ready" && list.data.length > 0 && (
        <ul className="grid gap-3" aria-label="Builds">
          {list.data.map((b) => (
            <li key={b.id}>
              <Link
                href={`/forge/${b.id}`}
                className="block rounded-[var(--radius-lg)] border border-border bg-surface p-5 transition-colors hover:border-border-strong hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="font-medium text-ink">{b.title}</p>
                  <Badge tone={statusTone(b.status)}>{STATUS_LABEL[b.status]}</Badge>
                </div>
                <p className="mt-1 line-clamp-2 text-sm text-ink-2">{b.requirements}</p>
                <p className="mt-3 text-xs text-muted">
                  {b.milestones_total > 0 ? `${b.milestones_done} of ${b.milestones_total} milestones · ` : ""}
                  Started {when(b.created_at)}
                </p>
              </Link>
            </li>
          ))}
        </ul>
      )}

      {roles.status === "ready" && (
        <section className="mt-10" aria-labelledby="roster">
          <h2 id="roster" className="mb-3 text-sm font-semibold text-ink">
            The Forge team
          </h2>
          <ul className="grid gap-2 sm:grid-cols-3">
            {roles.data.map((r) => (
              <li key={r.name} className="rounded-[var(--radius-md)] border border-border p-3">
                <p className="text-sm font-medium text-ink">{r.title}</p>
                <p className="mt-0.5 text-xs text-ink-2">{r.description}</p>
                <p className="mt-1 text-[11px] text-muted">{r.writes ? "Reads and writes project files" : "Read-only"}</p>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
