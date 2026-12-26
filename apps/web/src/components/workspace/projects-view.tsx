"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { FolderGit2, FolderPlus } from "lucide-react";
import { Alert, Button, EmptyState, PageHeader, Panel, Segmented, Skeleton, TextField } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { useAsync } from "@/lib/use-async";
import { workspace, type Template } from "@/lib/workspace";

const TEMPLATES: { value: Template; label: string; hint: string }[] = [
  { value: "blank", label: "Blank", hint: "An empty folder." },
  { value: "python", label: "Python", hint: "app.py, a pytest test and a README." },
  { value: "web", label: "Web page", hint: "index.html, style.css and app.js, with a live preview." },
  { value: "research", label: "Research", hint: "A notes document and a sources list." },
];

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function ProjectsView() {
  const router = useRouter();
  const list = useAsync(() => workspace.projects(), []);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [template, setTemplate] = useState<Template>("python");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  async function create(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const p = await workspace.createProject(name.trim(), description.trim(), template);
      router.push(`/workspace/${p.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-8">
      <PageHeader
        title="Workspace"
        description="Projects where you and the agents write documents and code together. Every change is versioned, and you can see what each agent did."
        actions={
          !creating && (
            <Button onClick={() => setCreating(true)}>
              <FolderPlus className="size-4" aria-hidden /> New project
            </Button>
          )
        }
      />

      {creating && (
        <Panel className="mb-8">
          <form onSubmit={create} className="flex flex-col gap-5" aria-label="New project">
            <h2 className="text-lg font-semibold text-ink">New project</h2>
            <TextField label="Name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required autoFocus />
            <TextField
              label="Description (optional)"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              maxLength={2000}
            />
            <div className="flex flex-col gap-2">
              <span className="text-[13px] font-medium text-ink-2" id="tpl-label">
                Start from
              </span>
              <Segmented label="Start from" value={template} onChange={setTemplate} options={TEMPLATES} />
              <p className="text-xs text-muted">{TEMPLATES.find((t) => t.value === template)?.hint}</p>
            </div>
            {error && <Alert requestId={error.requestId}>{error.message}</Alert>}
            <div className="flex gap-2">
              <Button type="submit" loading={busy} disabled={!name.trim()}>
                Create project
              </Button>
              <Button type="button" variant="ghost" onClick={() => setCreating(false)}>
                Cancel
              </Button>
            </div>
          </form>
        </Panel>
      )}

      {list.status === "loading" && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Skeleton className="h-24" />
          <Skeleton className="h-24" />
        </div>
      )}
      {list.status === "error" && <Alert requestId={list.error?.requestId}>{list.error?.message}</Alert>}
      {list.status === "ready" && list.data?.length === 0 && !creating && (
        <EmptyState
          icon={<FolderGit2 className="size-8" aria-hidden />}
          title="No projects yet"
          action={<Button onClick={() => setCreating(true)}>Create your first project</Button>}
        >
          A project is a folder on this PC. You edit its files here, run its tests, preview web pages and
          ask agents to write or review code and documents in it.
        </EmptyState>
      )}
      {list.status === "ready" && !!list.data?.length && (
        <ul className="grid gap-3 sm:grid-cols-2" aria-label="Projects">
          {list.data.map((p) => (
            <li key={p.id}>
              <Link
                href={`/workspace/${p.id}`}
                className="block rounded-[var(--radius-lg)] border border-border bg-surface p-5 transition-colors hover:border-border-strong hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <p className="font-medium text-ink">{p.name}</p>
                {p.description && <p className="mt-1 line-clamp-2 text-sm text-ink-2">{p.description}</p>}
                <p className="mt-3 text-xs text-muted">Updated {when(p.updated_at)}</p>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
