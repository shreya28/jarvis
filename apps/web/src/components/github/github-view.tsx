"use client";

import { useCallback, useState } from "react";
import Link from "next/link";
import { FileText, GitBranch, GitMerge, GitPullRequest, Import, MessageSquare, ShieldAlert } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, EmptyState, PageHeader, Panel, Segmented, Skeleton } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  CHECKS,
  LEVEL_TONE,
  changeCount,
  findingPlace,
  github,
  mergeBlocker,
  type Finding,
  type GhStatus,
  type Pull,
} from "@/lib/github";
import { useAsync } from "@/lib/use-async";

const AREA =
  "w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3.5 py-2.5 text-[15px] text-ink placeholder:text-muted focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";
const INPUT = AREA.replace("py-2.5", "h-10 py-0");
const CODE = "font-mono text-[13px] text-ink";

type Tab = "overview" | "pulls" | "issues" | "branches" | "commits" | "security" | "workspace";
const TABS: { value: Tab; label: string }[] = [
  { value: "overview", label: "Overview" },
  { value: "pulls", label: "Pull requests" },
  { value: "issues", label: "Issues" },
  { value: "branches", label: "Branches" },
  { value: "commits", label: "Commits" },
  { value: "security", label: "Security" },
  { value: "workspace", label: "Workspace" },
];

function useAction() {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const run = useCallback(async <T,>(key: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(key);
    setError(null);
    try {
      return await fn();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err
          : new ApiError({ type: "about:blank", title: "Error", status: 0, detail: "Something went wrong." }),
      );
      return undefined;
    } finally {
      setBusy(null);
    }
  }, []);
  return { busy, error, run };
}

function Failure({ error }: { error: ApiError | null }) {
  if (!error) return null;
  return (
    <div className="mt-3">
      <Alert requestId={error.requestId}>{error.message}</Alert>
    </div>
  );
}

function Loading<T>({ state, children }: { state: ReturnType<typeof useAsync<T>>; children: (data: T) => React.ReactNode }) {
  if (state.status === "loading") return <Skeleton className="h-40" />;
  if (state.status === "error") return <Alert requestId={state.error.requestId}>{state.error.message}</Alert>;
  return <>{children(state.data as T)}</>;
}

function Findings({ items }: { items: Finding[] }) {
  if (!items.length) return <p className="text-sm text-ink-2">No automated check fired.</p>;
  return (
    <ul className="space-y-1.5">
      {items.map((f, i) => (
        <li key={i} className="flex flex-wrap items-start gap-2 text-sm">
          <Badge tone={LEVEL_TONE[f.level]}>{f.level}</Badge>
          <span className="font-mono text-[13px] text-ink-2">{findingPlace(f)}</span>
          <span className="text-ink">{f.text}</span>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------------------------------ setup

function SetupSteps({ status }: { status: GhStatus }) {
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Set up GitHub</h2>
      {status.configured && status.message && <p className="mt-1 text-sm text-warning">{status.message}</p>}
      <p className="mt-1 text-sm text-ink-2">
        JARVIS uses your own GitHub App, installed only on the repositories you choose. You do this once on GitHub;
        JARVIS never sees your GitHub password.
      </p>
      <ol className="mt-4 list-decimal space-y-1.5 pl-5 text-sm text-ink-2">
        <li>On GitHub, go to Settings → Developer settings → GitHub Apps → New GitHub App. Turn off the webhook.</li>
        <li>
          Repository permissions: Metadata read; Contents, Pull requests and Issues read and write; Checks, Commit
          statuses and Actions read and write; Dependabot alerts read.
        </li>
        <li>Create it, note the App ID, generate a private key (.pem) and keep it outside the JARVIS folder.</li>
        <li>Install the App on the repositories JARVIS may use.</li>
        <li>
          In <code className={CODE}>.env</code> set <code className={CODE}>JARVIS_GITHUB_APP_ID</code> and{" "}
          <code className={CODE}>JARVIS_GITHUB_PRIVATE_KEY_PATH</code>, then restart the API.
        </li>
      </ol>
      <p className="mt-3 text-[13px] text-muted">The full guide is in the README, under Using GitHub.</p>
    </Panel>
  );
}

// ---------------------------------------------------------------------------------------- overview

function OverviewTab({ repo }: { repo: string }) {
  const o = useAsync(() => github.overview(repo), [repo]);
  return (
    <Loading state={o}>
      {(d) => (
        <div className="grid gap-4 lg:grid-cols-2">
          <Panel>
            <h2 className="text-base font-semibold text-ink">Codebase</h2>
            <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
              <dt className="text-ink-2">Stack</dt>
              <dd className="text-ink">{d.stack.join(", ") || "not detected"}</dd>
              <dt className="text-ink-2">Languages</dt>
              <dd className="text-ink">{d.languages.map((l) => `${l.language} ${l.percent}%`).join(", ") || "—"}</dd>
              <dt className="text-ink-2">Files</dt>
              <dd className="text-ink">{d.files}</dd>
              <dt className="text-ink-2">Tests</dt>
              <dd className="text-ink">{d.tests.count ? `${d.tests.count} test files` : "none found"}</dd>
              <dt className="text-ink-2">CI</dt>
              <dd className="text-ink">{d.ci_workflows.length ? d.ci_workflows.join(", ") : "none"}</dd>
              <dt className="text-ink-2">Docs</dt>
              <dd className="text-ink">
                {[d.docs.readme && "README", d.docs.licence && "licence", d.docs.contributing && "contributing"]
                  .filter(Boolean)
                  .join(", ") || "none"}
              </dd>
            </dl>
          </Panel>
          <Panel>
            <h2 className="text-base font-semibold text-ink">Findings</h2>
            <p className="mb-3 text-[13px] text-muted">Rule-based checks; each says why it fired.</p>
            <Findings items={d.findings} />
          </Panel>
        </div>
      )}
    </Loading>
  );
}

// ----------------------------------------------------------------------------------- pull requests

function PullPanel({ repo, number, onDone }: { repo: string; number: number; onDone: () => void }) {
  const pr = useAsync(() => github.pull(repo, number), [repo, number]);
  const act = useAction();
  const [draft, setDraft] = useState<{ id: string; body: string; findings: Finding[] } | null>(null);
  const [posting, setPosting] = useState(false);
  const [merging, setMerging] = useState(false);
  const [typed, setTyped] = useState("");
  const [note, setNote] = useState<string | null>(null);

  return (
    <Loading state={pr}>
      {(p: Pull) => (
        <Panel>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-ink">
              #{p.number} {p.title}
            </h2>
            <Badge tone={CHECKS[p.checks.state].tone}>{CHECKS[p.checks.state].label}</Badge>
            {p.draft && <Badge tone="warning">Draft</Badge>}
            {p.base_protected && <Badge tone="accent">{p.base} is protected</Badge>}
          </div>
          <p className="mt-1 text-[13px] text-ink-2">
            {p.author} wants to merge <code className={CODE}>{p.head}</code> into <code className={CODE}>{p.base}</code> ·{" "}
            {p.files.length} files
          </p>
          <ul className="mt-2 max-h-40 overflow-auto text-[13px] text-ink-2">
            {p.files.map((f) => (
              <li key={f.path} className="font-mono">
                {f.status} {f.path} (+{f.additions} −{f.deletions})
              </li>
            ))}
          </ul>
          {note && (
            <p role="status" className="mt-3 text-sm text-success">
              {note}
            </p>
          )}
          <div className="mt-4 flex flex-wrap gap-2">
            <Button
              variant="outline"
              loading={act.busy === "review"}
              onClick={async () => {
                const r = await act.run("review", () => github.review(repo, number));
                if (r) setDraft({ id: r.id, body: r.body, findings: r.findings });
              }}
            >
              <MessageSquare className="size-4" aria-hidden /> Prepare review
            </Button>
            <Button disabled={p.merge_blocked !== null} onClick={() => setMerging(true)}>
              <GitMerge className="size-4" aria-hidden /> Merge…
            </Button>
            {p.merge_blocked && <span className="self-center text-xs text-muted">{p.merge_blocked}</span>}
          </div>
          {draft && (
            <div className="mt-4">
              <h3 className="text-sm font-semibold text-ink">Review draft</h3>
              <div className="mt-2">
                <Findings items={draft.findings} />
              </div>
              <label htmlFor="review-body" className="mt-3 block text-[13px] font-medium text-ink-2">
                Comment to post
              </label>
              <textarea id="review-body" rows={8} className={AREA} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
              <Button className="mt-2" onClick={() => setPosting(true)}>
                Post as comment…
              </Button>
            </div>
          )}
          <Failure error={act.error} />
          {posting && draft && (
            <ConfirmDialog
              title="Post this review?"
              confirmLabel="Post comment"
              busy={act.busy === "post"}
              onCancel={() => setPosting(false)}
              onConfirm={async () => {
                const r = await act.run("post", () => github.postReview(draft.id, draft.body));
                setPosting(false);
                if (r) {
                  setDraft(null);
                  setNote("Review posted as a comment.");
                }
              }}
            >
              <p>
                It appears on pull request <strong className="text-ink">#{p.number}</strong> as a comment from your GitHub App.
                JARVIS never approves pull requests.
              </p>
            </ConfirmDialog>
          )}
          {merging && (
            <ConfirmDialog
              title={`Merge #${p.number} into ${p.base}?`}
              confirmLabel="Merge"
              busy={act.busy === "merge"}
              confirmDisabled={mergeBlocker(p, typed, p.base, p.base_protected) !== null}
              onCancel={() => setMerging(false)}
              onConfirm={async () => {
                const r = await act.run("merge", () => github.merge(repo, number, p.head_sha, p.base_protected ? typed.trim() : null));
                setMerging(false);
                if (r) {
                  setNote(`Merged into ${r.base}.`);
                  onDone();
                }
              }}
            >
              <p>
                This squashes {p.files.length} files into <strong className="text-ink">{p.base}</strong>. Only the commit you
                reviewed is merged; if new commits arrive, GitHub refuses.
              </p>
              {p.base_protected && (
                <>
                  <label htmlFor="confirm-branch" className="mt-3 block text-[13px] font-medium text-ink-2">
                    {p.base} is protected. Type its name to confirm.
                  </label>
                  <input id="confirm-branch" className={INPUT} value={typed} onChange={(e) => setTyped(e.target.value)} />
                </>
              )}
            </ConfirmDialog>
          )}
        </Panel>
      )}
    </Loading>
  );
}

function PullsTab({ repo }: { repo: string }) {
  const list = useAsync(() => github.pulls(repo), [repo]);
  const [open, setOpen] = useState<number | null>(null);
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <Panel>
        <Loading state={list}>
          {(items) =>
            items.length ? (
              <ul className="divide-y divide-border">
                {items.map((p) => (
                  <li key={p.number}>
                    <button
                      type="button"
                      onClick={() => setOpen(p.number)}
                      aria-current={open === p.number ? "true" : undefined}
                      className="w-full py-2.5 text-left text-sm hover:text-accent"
                    >
                      <span className="font-medium text-ink">
                        #{p.number} {p.title}
                      </span>
                      <span className="block text-[13px] text-ink-2">
                        {p.author} · {p.head} → {p.base} {p.draft ? "· draft" : ""}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState icon={<GitPullRequest className="size-5" />} title="No open pull requests" />
            )
          }
        </Loading>
      </Panel>
      {open !== null ? (
        <PullPanel key={open} repo={repo} number={open} onDone={() => void list.reload()} />
      ) : (
        <Panel>
          <p className="text-sm text-ink-2">Choose a pull request to review or merge.</p>
        </Panel>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ issues

function IssuesTab({ repo }: { repo: string }) {
  const list = useAsync(() => github.issues(repo), [repo]);
  const act = useAction();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [confirming, setConfirming] = useState(false);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel>
        <Loading state={list}>
          {(items) =>
            items.length ? (
              <ul className="divide-y divide-border">
                {items.map((i) => (
                  <li key={i.number} className="py-2.5 text-sm">
                    <a href={i.url} target="_blank" rel="noreferrer" className="font-medium text-ink hover:text-accent">
                      #{i.number} {i.title}
                    </a>
                    <span className="block text-[13px] text-ink-2">
                      {i.author} · {i.comments} comments {i.labels.length ? `· ${i.labels.join(", ")}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState title="No open issues" />
            )
          }
        </Loading>
      </Panel>
      <Panel>
        <h2 className="text-base font-semibold text-ink">New issue</h2>
        <label htmlFor="issue-title" className="mt-3 block text-[13px] font-medium text-ink-2">
          Title
        </label>
        <input id="issue-title" className={INPUT} value={title} onChange={(e) => setTitle(e.target.value)} />
        <label htmlFor="issue-body" className="mt-2 block text-[13px] font-medium text-ink-2">
          Description
        </label>
        <textarea id="issue-body" rows={5} className={AREA} value={body} onChange={(e) => setBody(e.target.value)} />
        <Button className="mt-2" disabled={!title.trim()} onClick={() => setConfirming(true)}>
          Open issue…
        </Button>
        <Failure error={act.error} />
        {confirming && (
          <ConfirmDialog
            title="Open this issue?"
            confirmLabel="Open issue"
            busy={act.busy === "issue"}
            onCancel={() => setConfirming(false)}
            onConfirm={async () => {
              const r = await act.run("issue", () => github.createIssue(repo, title, body));
              setConfirming(false);
              if (r) {
                setTitle("");
                setBody("");
                void list.reload();
              }
            }}
          >
            <p>
              “<strong className="text-ink">{title}</strong>” will be visible to everyone who can see {repo}.
            </p>
          </ConfirmDialog>
        )}
      </Panel>
    </div>
  );
}

// ---------------------------------------------------------------------------------------- branches

function BranchesTab({ repo }: { repo: string }) {
  const list = useAsync(() => github.branches(repo), [repo]);
  const act = useAction();
  const [name, setName] = useState("jarvis/");
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel>
        <Loading state={list}>
          {(d) => (
            <ul className="divide-y divide-border">
              {d.branches.map((b) => (
                <li key={b.name} className="flex items-center gap-2 py-2 text-sm">
                  <GitBranch className="size-4 text-muted" aria-hidden />
                  <span className="font-mono text-ink">{b.name}</span>
                  {b.name === d.default_branch && <Badge>default</Badge>}
                  {b.protected && <Badge tone="accent">protected</Badge>}
                  <span className="ml-auto font-mono text-[13px] text-muted">{b.sha}</span>
                </li>
              ))}
            </ul>
          )}
        </Loading>
      </Panel>
      <Panel>
        <h2 className="text-base font-semibold text-ink">New branch</h2>
        <p className="mt-1 text-[13px] text-ink-2">Created from the default branch. An existing name is never reused.</p>
        <label htmlFor="branch-name" className="mt-3 block text-[13px] font-medium text-ink-2">
          Branch name
        </label>
        <input id="branch-name" className={INPUT} value={name} onChange={(e) => setName(e.target.value)} />
        <Button
          className="mt-2"
          loading={act.busy === "branch"}
          disabled={!name.trim()}
          onClick={async () => (await act.run("branch", () => github.createBranch(repo, name.trim()))) && void list.reload()}
        >
          Create branch
        </Button>
        <Failure error={act.error} />
      </Panel>
    </div>
  );
}

// ----------------------------------------------------------------------------------------- commits

function CommitsTab({ repo }: { repo: string }) {
  const c = useAsync(() => github.commits(repo), [repo]);
  return (
    <Loading state={c}>
      {(d) => (
        <div className="grid gap-4 lg:grid-cols-2">
          <Panel>
            <h2 className="text-base font-semibold text-ink">Last {d.days} days</h2>
            <p className="mt-1 text-sm text-ink-2">
              {d.count} commits by {d.authors.map((a) => `${a.login} (${a.commits})`).join(", ") || "nobody"}.
            </p>
            {d.findings.length > 0 && (
              <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-ink">
                {d.findings.map((f) => (
                  <li key={f}>{f}</li>
                ))}
              </ul>
            )}
            <h3 className="mt-4 text-sm font-semibold text-ink">Most changed files</h3>
            <ul className="mt-1 text-[13px] text-ink-2">
              {d.most_changed_files.map((f) => (
                <li key={f.path} className="font-mono">
                  {f.path} ({f.changes})
                </li>
              ))}
            </ul>
          </Panel>
          <Panel>
            <h2 className="text-base font-semibold text-ink">Recent commits</h2>
            <ul className="mt-2 divide-y divide-border text-sm">
              {d.recent.map((r) => (
                <li key={r.sha} className="py-1.5">
                  <span className="font-mono text-[13px] text-muted">{r.sha}</span> <span className="text-ink">{r.message}</span>
                  <span className="block text-[13px] text-ink-2">{r.author}</span>
                </li>
              ))}
            </ul>
          </Panel>
        </div>
      )}
    </Loading>
  );
}

// ---------------------------------------------------------------------------------------- security

function SecurityTab({ repo }: { repo: string }) {
  const v = useAsync(() => github.vulnerabilities(repo), [repo]);
  return (
    <Loading state={v}>
      {(d) => (
        <div className="grid gap-4 lg:grid-cols-2">
          <Panel>
            <h2 className="text-base font-semibold text-ink">Dependabot alerts (from GitHub)</h2>
            {!d.dependabot.available ? (
              <p className="mt-2 text-sm text-ink-2">{d.dependabot.reason}</p>
            ) : d.dependabot.alerts.length ? (
              <ul className="mt-2 space-y-2 text-sm">
                {d.dependabot.alerts.map((a, i) => (
                  <li key={i}>
                    <Badge tone={a.severity === "critical" || a.severity === "high" ? "danger" : "warning"}>{a.severity}</Badge>{" "}
                    <span className="font-medium text-ink">{a.package}</span> <span className="text-ink-2">({a.manifest})</span>
                    <span className="block text-[13px] text-ink-2">
                      {a.summary}
                      {a.fixed_in ? ` · fixed in ${a.fixed_in}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-sm text-ink-2">No open alerts.</p>
            )}
          </Panel>
          <Panel>
            <h2 className="flex items-center gap-2 text-base font-semibold text-ink">
              <ShieldAlert className="size-4" aria-hidden /> JARVIS pattern check
            </h2>
            <p className="mt-1 text-[13px] text-muted">{d.pattern_check.note}</p>
            {d.pattern_check.sensitive_files.length > 0 && (
              <p className="mt-2 text-sm text-ink">
                Files that usually hold secrets: <span className="font-mono">{d.pattern_check.sensitive_files.join(", ")}</span>
              </p>
            )}
            <ul className="mt-2 space-y-1 text-sm">
              {d.pattern_check.possible_secrets.map((s, i) => (
                <li key={i}>
                  <span className="font-mono text-[13px] text-ink-2">
                    {s.file}:{s.line}
                  </span>{" "}
                  <span className="text-ink">
                    Possible {s.kind} ({s.match})
                  </span>
                </li>
              ))}
            </ul>
            {!d.pattern_check.possible_secrets.length && !d.pattern_check.sensitive_files.length && (
              <p className="mt-2 text-sm text-ink-2">Nothing found in {d.pattern_check.files_scanned} files.</p>
            )}
          </Panel>
        </div>
      )}
    </Loading>
  );
}

// --------------------------------------------------------------------------------------- workspace

function ImportCard({ pid, onDone }: { pid: string; onDone: () => void }) {
  const c = useAsync(() => github.changes(pid), [pid]);
  const act = useAction();
  const [title, setTitle] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  return (
    <Loading state={c}>
      {(d) => (
        <li className="rounded-[var(--radius-md)] border border-border p-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-medium text-ink">
              {d.repo} @ {d.branch}
            </span>
            <span className="font-mono text-[13px] text-muted">{d.commit}</span>
            <Link href={`/workspace/${d.project_id}`} className="text-[13px] text-accent hover:underline">
              Open project
            </Link>
          </div>
          <p className="mt-1 text-[13px] text-ink-2">
            {d.files} files imported, {d.skipped.length} skipped · {changeCount(d)} changed since import
          </p>
          {note && (
            <p role="status" className="mt-2 text-sm text-success">
              {note}
            </p>
          )}
          <div className="mt-2 flex flex-wrap gap-2">
            <Button
              variant="outline"
              loading={act.busy === "readme"}
              onClick={async () => {
                const r = await act.run("readme", () => github.readme(pid));
                if (r) {
                  setNote(`${r.path} written in the project${r.placeholders ? ` with ${r.placeholders} [CONFIRM] placeholders to fill in` : ""}.`);
                  void c.reload();
                }
              }}
            >
              <FileText className="size-4" aria-hidden /> Write README draft
            </Button>
            <Button disabled={changeCount(d) === 0} onClick={() => setConfirming(true)}>
              <GitPullRequest className="size-4" aria-hidden /> Prepare pull request…
            </Button>
          </div>
          {d.pull_requests.length > 0 && (
            <ul className="mt-2 text-[13px] text-ink-2">
              {d.pull_requests.map((p) => (
                <li key={p.number}>
                  Draft pull request{" "}
                  <a href={p.url} target="_blank" rel="noreferrer" className="text-accent hover:underline">
                    #{p.number}
                  </a>{" "}
                  on <span className="font-mono">{p.branch}</span>
                </li>
              ))}
            </ul>
          )}
          <Failure error={act.error} />
          {confirming && (
            <ConfirmDialog
              title="Open a draft pull request?"
              confirmLabel="Open draft pull request"
              busy={act.busy === "pr"}
              confirmDisabled={!title.trim()}
              onCancel={() => setConfirming(false)}
              onConfirm={async () => {
                const r = await act.run("pr", () => github.preparePr(pid, title, ""));
                setConfirming(false);
                if (r) {
                  setNote(`Draft pull request #${r.number} opened on ${r.branch}.`);
                  void c.reload();
                  onDone();
                }
              }}
            >
              <p>
                {d.added.length} added, {d.changed.length} changed and {d.deleted.length} deleted files go to a new{" "}
                <span className="font-mono">jarvis/</span> branch, with a draft pull request into {d.branch}. Nothing is
                pushed to {d.branch}.
              </p>
              <label htmlFor="pr-title" className="mt-3 block text-[13px] font-medium text-ink-2">
                Pull request title
              </label>
              <input id="pr-title" className={INPUT} value={title} onChange={(e) => setTitle(e.target.value)} />
            </ConfirmDialog>
          )}
        </li>
      )}
    </Loading>
  );
}

function WorkspaceTab({ repo }: { repo: string }) {
  const list = useAsync(() => github.imports(), []);
  const act = useAction();
  const mine = list.status === "ready" ? list.data.filter((i) => i.repo === repo) : [];
  return (
    <Panel>
      <h2 className="text-base font-semibold text-ink">Work on {repo} in a workspace project</h2>
      <p className="mt-1 text-[13px] text-ink-2">
        Import copies the default branch&apos;s text files into a new project, where you, agents or Forge can change them.
        Hidden files, binaries and files that usually hold secrets are not copied, and a pull request never touches them.
      </p>
      <Button
        className="mt-3"
        loading={act.busy === "import"}
        onClick={async () => (await act.run("import", () => github.importRepo(repo))) && void list.reload()}
      >
        <Import className="size-4" aria-hidden /> Import into a workspace project
      </Button>
      <Failure error={act.error} />
      <ul className="mt-4 space-y-3">
        {mine.map((i) => (
          <ImportCard key={i.project_id} pid={i.project_id} onDone={() => void list.reload()} />
        ))}
      </ul>
    </Panel>
  );
}

// -------------------------------------------------------------------------------------------- view

function Connected({ status }: { status: GhStatus }) {
  const repos = useAsync(() => github.repos(), []);
  const [picked, setPicked] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  if (repos.status === "loading") return <Skeleton className="h-64" />;
  if (repos.status === "error") return <Alert requestId={repos.error.requestId}>{repos.error.message}</Alert>;
  if (!repos.data.length) return <EmptyState title="The GitHub App is not installed on any repository yet" />;
  const repo = picked ?? repos.data[0].full_name;
  return (
    <div className="space-y-4">
      <div className="flex min-w-0 flex-wrap items-end gap-3">
        <div className="min-w-0 max-w-full">
          <label htmlFor="repo" className="block text-[13px] font-medium text-ink-2">
            Repository ({status.repositories})
          </label>
          <select id="repo" className={`${INPUT} sm:min-w-64`} value={repo} onChange={(e) => setPicked(e.target.value)}>
            {repos.data.map((r) => (
              <option key={r.full_name} value={r.full_name}>
                {r.full_name}
                {r.private ? " (private)" : ""}
              </option>
            ))}
          </select>
        </div>
        {/* Seven sections are wider than a phone: the bar scrolls by itself instead of the page. */}
        <div className="max-w-full overflow-x-auto [&_button]:whitespace-nowrap">
          <Segmented label="Repository section" value={tab} onChange={setTab} options={TABS} />
        </div>
      </div>
      <div key={`${repo}-${tab}`}>
        {tab === "overview" && <OverviewTab repo={repo} />}
        {tab === "pulls" && <PullsTab repo={repo} />}
        {tab === "issues" && <IssuesTab repo={repo} />}
        {tab === "branches" && <BranchesTab repo={repo} />}
        {tab === "commits" && <CommitsTab repo={repo} />}
        {tab === "security" && <SecurityTab repo={repo} />}
        {tab === "workspace" && <WorkspaceTab repo={repo} />}
      </div>
    </div>
  );
}

export function GitHubView() {
  const status = useAsync(() => github.status(), []);
  if (status.status === "loading") return <Skeleton className="h-96" />;
  if (status.status === "error") return <Alert requestId={status.error.requestId}>{status.error.message}</Alert>;
  const st = status.data;
  return (
    <div>
      <PageHeader
        title="GitHub"
        description="Analyse repositories, review pull requests, manage issues and branches. Merging always needs your approval."
      />
      {st.ok ? <Connected status={st} /> : <SetupSteps status={st} />}
    </div>
  );
}
