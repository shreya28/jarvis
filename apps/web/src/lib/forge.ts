import { api } from "@/lib/api";

export type BuildStatus =
  | "planning"
  | "awaiting_approval"
  | "building"
  | "needs_attention"
  | "completed"
  | "failed"
  | "cancelled";

export type ForgeBuild = {
  id: string;
  project_id: string;
  title: string;
  requirements: string;
  status: BuildStatus;
  stage: string;
  test_command: string | null;
  plan_source: "model" | "fallback" | null;
  current_milestone: number;
  milestones_total: number;
  milestones_done: number;
  error: string | null;
  summary: string | null;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
  resumed_count: number;
};

export type TestRound = {
  round: number;
  command: string;
  command_id: string;
  status: string;
  exit_code: number | null;
  outcome: string;
  tests_ok: boolean;
  output_tail?: string;
  reasons?: string[];
  review?: { approved: boolean; issues: string[]; notes: string } | null;
};

export type CheckpointReport = {
  position: number;
  title: string;
  status: string;
  plan: string;
  files: { path: string; operation: string; actor: string }[];
  tests: { round: number; command: string; status: string; outcome: string }[];
  final_result: string;
  errors_found: string[];
  errors_resolved: string[];
  remaining: string[];
  acceptance: { criterion: string; met: boolean; evidence?: string }[];
};

export type Milestone = {
  position: number;
  title: string;
  goal: string;
  roles: string[];
  acceptance: string[];
  status: "pending" | "in_progress" | "done" | "failed";
  round: number;
  history: TestRound[];
  report: CheckpointReport | null;
  commit: string | null;
  started_at: string | null;
  finished_at: string | null;
};

export type ForgeEvent = {
  id: string;
  kind: "stage" | "turn" | "test" | "review" | "checkpoint" | "approval" | "error" | "note";
  stage: string;
  role: string | null;
  milestone: number | null;
  title: string;
  detail: Record<string, unknown>;
  command_id: string | null;
  created_at: string;
};

export type ForgeBuildDetail = ForgeBuild & {
  spec: string | null;
  architecture: string | null;
  plan_feedback: string | null;
  revisions: number;
  approved_at: string | null;
  plan_hash: string | null;
  git_available: boolean | null;
  security: { findings: { severity?: string; file?: string; issue?: string }[]; summary: string } | null;
  milestones: Milestone[];
  events: ForgeEvent[];
};

export type ForgeRole = {
  name: string;
  title: string;
  description: string;
  tools: { name: string; level: number }[];
  writes: boolean;
};

const F = "/api/v1/forge";

export const forge = {
  roles: () => api<ForgeRole[]>(`${F}/roles`),
  builds: () => api<ForgeBuild[]>(`${F}/builds`),
  build: (id: string) => api<ForgeBuildDetail>(`${F}/builds/${id}`),
  start: (requirements: string, title?: string) =>
    api<ForgeBuild>(`${F}/builds`, { method: "POST", body: JSON.stringify({ requirements, title: title || null }) }),
  approve: (id: string, planHash: string) =>
    api<ForgeBuildDetail>(`${F}/builds/${id}/approve`, { method: "POST", body: JSON.stringify({ plan_hash: planHash }) }),
  revise: (id: string, feedback: string) =>
    api<ForgeBuildDetail>(`${F}/builds/${id}/revise`, { method: "POST", body: JSON.stringify({ feedback }) }),
  retry: (id: string) => api<ForgeBuildDetail>(`${F}/builds/${id}/retry`, { method: "POST" }),
  cancel: (id: string) => api<ForgeBuildDetail>(`${F}/builds/${id}/cancel`, { method: "POST" }),
};

/** The spec's 12-step workflow, as Forge's stages. */
export const WORKFLOW: { stage: string; label: string }[] = [
  { stage: "specification", label: "Specification" },
  { stage: "architecture", label: "Architecture" },
  { stage: "milestones", label: "Milestones" },
  { stage: "plan_review", label: "Your approval" },
  { stage: "structure", label: "Project structure" },
  { stage: "implement", label: "Implement" },
  { stage: "test", label: "Run tests" },
  { stage: "review", label: "Review" },
  { stage: "fix", label: "Fix" },
  { stage: "docs", label: "Docs" },
  { stage: "checkpoint", label: "Checkpoint" },
  { stage: "security", label: "Security review" },
];

/** "done", "current" or "todo" for a workflow step, given where the build is. The milestone steps repeat
 * for every milestone, so they show the current milestone's progress. */
export function stepState(build: Pick<ForgeBuild, "stage" | "status">, step: string): "done" | "current" | "todo" {
  if (build.status === "completed") return "done";
  if (step === build.stage) return "current";
  const order = WORKFLOW.map((w) => w.stage);
  return order.indexOf(step) < order.indexOf(build.stage) ? "done" : "todo";
}

export const STATUS_LABEL: Record<BuildStatus, string> = {
  planning: "Planning",
  awaiting_approval: "Waiting for your approval",
  building: "Building",
  needs_attention: "Needs your attention",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

export function statusTone(status: BuildStatus): "neutral" | "accent" | "success" | "warning" | "danger" {
  switch (status) {
    case "completed":
      return "success";
    case "awaiting_approval":
    case "needs_attention":
      return "warning";
    case "failed":
      return "danger";
    case "planning":
    case "building":
      return "accent";
    default:
      return "neutral";
  }
}

export function isWorking(status: BuildStatus): boolean {
  return status === "planning" || status === "building";
}

const ROLE_TITLES: Record<string, string> = {
  architect: "Architect",
  frontend: "Frontend Engineer",
  backend: "Backend Engineer",
  database: "Database Engineer",
  ai: "AI Engineer",
  devops: "DevOps Engineer",
  qa: "QA Engineer",
  security: "Security Engineer",
  reviewer: "Code Reviewer",
};

export function roleTitle(role: string): string {
  return ROLE_TITLES[role.replace(/^forge-/, "")] ?? role;
}
