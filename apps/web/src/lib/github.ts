import { api } from "@/lib/api";
import type { BadgeTone } from "@/components/ui";

/** GitHub (Phase 12, ADR 0013): the owner's GitHub App; reads, jarvis/ branches, draft PRs, gated merges. */

export type GhStatus = { configured: boolean; ok: boolean; repositories: number; message: string };
export type Repo = {
  full_name: string;
  private: boolean;
  default_branch: string;
  description: string;
  language: string | null;
  open_issues: number;
  updated_at: string | null;
  url: string;
};
export type Finding = { level: "high" | "medium" | "low" | "info"; text: string; file?: string | null; line?: number | null };
export type Overview = {
  repo: string;
  default_branch: string;
  description: string;
  files: number;
  bytes: number;
  truncated_tree: boolean;
  top_folders: { folder: string; files: number }[];
  languages: { language: string; percent: number }[];
  stack: string[];
  tests: { count: number; examples: string[] };
  ci_workflows: string[];
  docs: { readme: string | null; licence: string | null; contributing: boolean; changelog: boolean };
  docker: boolean;
  large_files: { path: string; bytes: number }[];
  sensitive_files: string[];
  findings: Finding[];
  commit: string;
  url: string;
};
export type CommitReport = {
  days: number;
  count: number;
  merges: number;
  latest: string | null;
  authors: { login: string; commits: number }[];
  kinds: Record<string, number>;
  most_changed_files: { path: string; changes: number }[];
  large_commits: { sha: string; lines: number; message: string }[];
  unclear_messages: { sha: string; message: string }[];
  findings: string[];
  recent: { sha: string; message: string; author: string | null; date: string | null }[];
};
export type Branch = { name: string; protected: boolean; sha: string };
export type Checks = { state: "passing" | "failing" | "pending" | "none"; failing: string[]; pending: string[]; passing: string[] };
export type PullSummary = {
  number: number;
  title: string;
  author: string | null;
  state: string;
  draft: boolean;
  base: string;
  head: string;
  head_sha: string;
  updated_at: string | null;
  url: string;
};
export type Review = {
  id: string;
  head_sha: string;
  findings: Finding[];
  model_notes: string | null;
  model: string | null;
  body: string;
  posted_url: string | null;
  posted_at: string | null;
  created_at: string | null;
};
export type Pull = PullSummary & {
  body: string;
  mergeable: boolean | null;
  files: { path: string; status: string; additions: number; deletions: number }[];
  base_protected: boolean;
  checks: Checks;
  reviews: Review[];
  merge_blocked: string | null;
};
export type Issue = {
  number: number;
  title: string;
  state: string;
  author: string | null;
  labels: string[];
  comments: number;
  updated_at: string | null;
  url: string;
  body: string;
};
export type Vulnerabilities = {
  dependabot: {
    available: boolean;
    reason?: string;
    alerts: { package: string; ecosystem: string; manifest: string; severity: string; summary: string; fixed_in: string | null; url: string }[];
  };
  pattern_check: {
    note: string;
    sensitive_files: string[];
    possible_secrets: { file: string; kind: string; line: number; match: string }[];
    files_scanned: number;
  };
};
export type ImportInfo = {
  project_id: string;
  repo: string;
  branch: string;
  commit: string;
  files: number;
  skipped: string[];
  pull_requests: { number: number; url: string; branch: string; created_at: string }[];
};
export type Changes = ImportInfo & { added: string[]; changed: string[]; deleted: string[] };

const G = "/api/v1/github";
const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });
const q = (repo: string, extra: Record<string, string> = {}) => new URLSearchParams({ repo, ...extra }).toString();

export const github = {
  status: () => api<GhStatus>(`${G}/status`),
  repos: () => api<Repo[]>(`${G}/repos`),
  overview: (repo: string) => api<Overview>(`${G}/overview?${q(repo)}`),
  commits: (repo: string) => api<CommitReport>(`${G}/commits?${q(repo)}`),
  branches: (repo: string) => api<{ default_branch: string; branches: Branch[] }>(`${G}/branches?${q(repo)}`),
  createBranch: (repo: string, name: string) =>
    api<{ name: string; from: string; sha: string }>(`${G}/branches`, { method: "POST", ...json({ repo, name }) }),
  pulls: (repo: string) => api<PullSummary[]>(`${G}/pulls?${q(repo)}`),
  pull: (repo: string, n: number) => api<Pull>(`${G}/pulls/${n}?${q(repo)}`),
  review: (repo: string, n: number) => api<Review>(`${G}/pulls/${n}/review`, { method: "POST", ...json({ repo }) }),
  postReview: (id: string, body: string) =>
    api<Review>(`${G}/reviews/${id}/post`, { method: "POST", ...json({ body, confirm: true }) }),
  merge: (repo: string, n: number, head_sha: string, confirm_branch: string | null) =>
    api<{ merged: boolean; sha: string; base: string }>(`${G}/pulls/${n}/merge`, {
      method: "POST",
      ...json({ repo, head_sha, confirm_branch, confirm: true }),
    }),
  issues: (repo: string) => api<Issue[]>(`${G}/issues?${q(repo)}`),
  createIssue: (repo: string, title: string, body: string) =>
    api<Issue>(`${G}/issues`, { method: "POST", ...json({ repo, title, body, confirm: true }) }),
  vulnerabilities: (repo: string) => api<Vulnerabilities>(`${G}/vulnerabilities?${q(repo)}`),
  imports: () => api<ImportInfo[]>(`${G}/imports`),
  importRepo: (repo: string) => api<ImportInfo>(`${G}/imports`, { method: "POST", ...json({ repo }) }),
  changes: (pid: string) => api<Changes>(`${G}/imports/${pid}`),
  readme: (pid: string) =>
    api<{ path: string; replaced_existing: boolean; placeholders: number }>(`${G}/imports/${pid}/readme`, { method: "POST" }),
  preparePr: (pid: string, title: string, body: string) =>
    api<{ number: number; url: string; branch: string }>(`${G}/imports/${pid}/pull-request`, {
      method: "POST",
      ...json({ title, body, confirm: true }),
    }),
};

export const LEVEL_TONE: Record<Finding["level"], BadgeTone> = {
  high: "danger",
  medium: "warning",
  low: "neutral",
  info: "neutral",
};

export const CHECKS: Record<Checks["state"], { label: string; tone: BadgeTone }> = {
  passing: { label: "Checks passing", tone: "success" },
  failing: { label: "Checks failing", tone: "danger" },
  pending: { label: "Checks running", tone: "warning" },
  none: { label: "No checks", tone: "neutral" },
};

/** Where a finding points: "src/app.js:12", "src/app.js" or "overall". */
export function findingPlace(f: Finding): string {
  if (!f.file) return "overall";
  return f.line ? `${f.file}:${f.line}` : f.file;
}

/** Why the merge button is disabled, or null when merging can be asked for. */
export function mergeBlocker(pr: Pick<Pull, "merge_blocked" | "state">, typed: string, base: string, protectedBase: boolean): string | null {
  if (pr.merge_blocked) return pr.merge_blocked;
  if (protectedBase && typed.trim() !== base) return `Type ${base} to confirm.`;
  return null;
}

export function changeCount(c: Pick<Changes, "added" | "changed" | "deleted">): number {
  return c.added.length + c.changed.length + c.deleted.length;
}
