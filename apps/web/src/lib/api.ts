/**
 * JARVIS API client.
 * - Same-origin requests only (Next.js proxies /api and /health to FastAPI).
 * - The access token lives in memory only; the refresh token is an httpOnly cookie the browser sends
 *   to /api/v1/auth/* automatically.
 * - Concurrent 401s share ONE refresh call, because the server treats a reused refresh token as theft.
 */

export type Problem = {
  type: string;
  title: string;
  status: number;
  detail: string;
  request_id?: string | null;
  errors?: { field: string; message: string }[];
};

export class ApiError extends Error {
  readonly status: number;
  readonly problem: Problem;
  constructor(problem: Problem) {
    super(problem.detail || problem.title);
    this.name = "ApiError";
    this.status = problem.status;
    this.problem = problem;
  }
  get requestId(): string | null {
    return this.problem.request_id ?? null;
  }
}

export type User = {
  id: string;
  email: string;
  display_name: string;
  role: string;
  created_at: string;
};

export type TokenResponse = {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
};

export type AuthStatus = { setup_required: boolean; registration_open: boolean };

export type HealthCheck = { name: string; status: "ok" | "down"; latency_ms?: number; error?: string };
export type Readiness = { status: "ok" | "degraded"; version: string; checks: HealthCheck[] };
export type SystemInfo = { version: string; environment: string; migration_revision: string | null };

// Phase 7: reliability
export type BreakerState = "closed" | "open" | "half_open";
export type ProviderBreaker = {
  name: string;
  label: string;
  configured: boolean;
  state: BreakerState;
  recent_failures: number;
  threshold: number;
  retry_in_seconds: number;
  last_error: string | null;
  times_opened: number;
  total_failures: number;
  total_successes: number;
};
export type Reliability = {
  status: "ok" | "degraded";
  services: { name: string; status: "ok" | "down"; latency_ms?: number | null; error?: string | null }[];
  providers: ProviderBreaker[];
  agents: {
    active_runs: number;
    waiting_approval: number;
    resumed_24h: number;
    gave_up_24h: number;
    interrupted_actions_24h: number;
    lease_seconds: number;
    sweep_seconds: number;
    max_resumes: number;
    worker: string;
  };
  telemetry_exporters: string[];
  trace_id: string | null;
};

let accessToken: string | null = null;
let refreshInFlight: Promise<TokenResponse | null> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export async function toProblem(res: Response): Promise<Problem> {
  try {
    const body = (await res.json()) as Partial<Problem>;
    return {
      type: body.type ?? "about:blank",
      title: body.title ?? res.statusText ?? "Request failed",
      status: body.status ?? res.status,
      detail: body.detail ?? body.title ?? "Request failed",
      request_id: body.request_id ?? res.headers.get("x-request-id"),
      errors: body.errors,
    };
  } catch {
    return {
      type: "about:blank",
      title: "Request failed",
      status: res.status,
      detail:
        res.status >= 500 || res.status === 0
          ? "JARVIS core is not reachable. Is the API running?"
          : `Request failed (${res.status}).`,
      request_id: res.headers.get("x-request-id"),
    };
  }
}

export async function raw(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (accessToken && !headers.has("Authorization")) headers.set("Authorization", `Bearer ${accessToken}`);
  try {
    return await fetch(path, { ...init, headers, credentials: "same-origin" });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError({
      type: "network-error",
      title: "Network error",
      status: 0,
      detail: "JARVIS core is not reachable. Is the API running?",
    });
  }
}

/** Exchange the refresh cookie for a new access token. Single-flight. Returns null when signed out. */
export function refreshSession(): Promise<TokenResponse | null> {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      const res = await raw("/api/v1/auth/refresh", { method: "POST" });
      if (res.status === 204 || res.status === 401) {
        setAccessToken(null);
        return null;
      }
      if (!res.ok) throw new ApiError(await toProblem(res));
      const body = (await res.json()) as TokenResponse;
      setAccessToken(body.access_token);
      return body;
    })().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

export async function api<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const res = await raw(path, init);
  if (res.status === 401 && retry && !path.startsWith("/api/v1/auth/")) {
    const refreshed = await refreshSession();
    if (refreshed) return api<T>(path, init, false);
  }
  if (!res.ok) throw new ApiError(await toProblem(res));
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const auth = {
  status: () => api<AuthStatus>("/api/v1/auth/status"),
  async login(email: string, password: string) {
    const body = await api<TokenResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    setAccessToken(body.access_token);
    return body;
  },
  async register(email: string, display_name: string, password: string) {
    const body = await api<TokenResponse>("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, display_name, password }),
    });
    setAccessToken(body.access_token);
    return body;
  },
  async logout() {
    try {
      await api<void>("/api/v1/auth/logout", { method: "POST" });
    } finally {
      setAccessToken(null);
    }
  },
  me: () => api<User>("/api/v1/auth/me"),
};

export const system = {
  /** Readiness returns 503 with a body when degraded; both are meaningful answers. */
  async readiness(): Promise<Readiness> {
    const res = await raw("/health/ready");
    if (res.status === 200 || res.status === 503) return (await res.json()) as Readiness;
    throw new ApiError(await toProblem(res));
  },
  info: () => api<SystemInfo>("/api/v1/system/info"),
  reliability: () => api<Reliability>("/api/v1/system/reliability"),
  resetBreaker: (name: string) =>
    api<ProviderBreaker>(`/api/v1/system/breakers/${encodeURIComponent(name)}/reset`, { method: "POST" }),
};

// ---------------------------------------------------------------- Phase 2

export type NotificationLevel = "info" | "success" | "warning" | "error";
export type Notification = {
  id: string;
  level: NotificationLevel;
  title: string;
  body: string | null;
  source: string;
  link: string | null;
  read_at: string | null;
  created_at: string;
};
export type NotificationList = { items: Notification[]; unread: number };

export type ActivityItem = {
  id: number;
  action: string;
  category: string;
  label: string;
  detail: Record<string, unknown>;
  request_id: string | null;
  created_at: string;
};
export type ActivityPage = { items: ActivityItem[]; next_before: number | null };

export type QuietHours = { enabled: boolean; start: string; end: string };
export type UserSettings = {
  theme: "dark" | "light" | "system";
  reduced_motion: "system" | "on" | "off";
  density: "comfortable" | "compact";
  assistant_name: string;
  timezone: string;
  quiet_hours: QuietHours;
  desktop_notifications: boolean;
  default_model: string | null;
  fallback_models: string[];
  speak_replies: "voice" | "always" | "never";
  voice_auto_send: boolean;
  wake_word_enabled: boolean;
  use_memory: boolean;
  learn_from_conversations: boolean;
  agents_auto_reversible: boolean;
};

export type SessionInfo = {
  id: string;
  created_at: string;
  expires_at: string;
  user_agent: string | null;
  ip: string | null;
  current: boolean;
};

function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") s.set(k, String(v));
  const out = s.toString();
  return out ? `?${out}` : "";
}

export const notifications = {
  list: (opts: { unreadOnly?: boolean; limit?: number } = {}) =>
    api<NotificationList>(`/api/v1/notifications${qs({ unread_only: opts.unreadOnly, limit: opts.limit })}`),
  markRead: (id: string) => api<void>(`/api/v1/notifications/${encodeURIComponent(id)}/read`, { method: "POST" }),
  markAllRead: () => api<void>("/api/v1/notifications/read-all", { method: "POST" }),
};

export const activity = {
  list: (opts: { limit?: number; before?: number | null; category?: string | null } = {}) =>
    api<ActivityPage>(`/api/v1/activity${qs({ limit: opts.limit, before: opts.before, category: opts.category })}`),
};

export const settings = {
  get: () => api<UserSettings>("/api/v1/settings"),
  patch: (changes: Partial<UserSettings>) =>
    api<UserSettings>("/api/v1/settings", { method: "PATCH", body: JSON.stringify(changes) }),
};

export const sessions = {
  list: () => api<SessionInfo[]>("/api/v1/auth/sessions"),
  revoke: (id: string) => api<void>(`/api/v1/auth/sessions/${encodeURIComponent(id)}`, { method: "DELETE" }),
  logoutAll: async () => {
    try {
      await api<void>("/api/v1/auth/logout-all", { method: "POST" });
    } finally {
      setAccessToken(null);
    }
  },
};

// ---------------------------------------------------------------------------------------- memory

export type MemoryKind =
  | "fact"
  | "preference"
  | "person"
  | "project"
  | "decision"
  | "goal"
  | "date"
  | "config"
  | "event"
  | "other";
export const MEMORY_KINDS: MemoryKind[] = [
  "fact",
  "preference",
  "person",
  "project",
  "decision",
  "goal",
  "date",
  "config",
  "event",
  "other",
];
export type EntityType = "person" | "project" | "place" | "organisation" | "thing";
export type MemoryLink = { id: string; name: string; type: EntityType; relation: string };
export type EntityInput = { name: string; type?: EntityType; relation?: string };

export type MemoryItem = {
  id: string;
  kind: MemoryKind;
  subject: string;
  content: string;
  importance: number;
  pinned: boolean;
  source: "manual" | "conversation" | "import" | "agent";
  source_conversation_id: string | null;
  source_message_id: string | null;
  happened_on: string | null;
  entities: MemoryLink[];
  outcome?: "created" | "updated" | "unchanged" | "duplicate" | null;
  version: number;
  use_count: number;
  last_used_at: string | null;
  created_at: string;
  updated_at: string;
  embedded: boolean;
  score: number | null;
  reasons: string[];
};
export type MemoryVersion = {
  version: number;
  subject: string;
  content: string;
  reason: string;
  source: string;
  source_message_id: string | null;
  created_at: string;
};
export type MemoryDetail = MemoryItem & { versions: MemoryVersion[] };
export type MemoryList = { items: MemoryItem[]; total: number };
export type MemoryStats = {
  total: number;
  by_kind: Record<MemoryKind, number>;
  by_source: Record<string, number>;
  embedded: number;
  pending_embeddings: number;
  embed_model: string;
  procedures: number;
};
export type Episode = {
  message_id: string;
  conversation_id: string;
  conversation_title: string;
  role: string;
  snippet: string;
  created_at: string;
};
export type MemoryEntity = { id: string; name: string; type: EntityType; memories: number };
export type MemoryGraph = {
  nodes: MemoryEntity[];
  edges: { source: string; target: string; label: string; item_id: string }[];
};
export type TimelineEntry = {
  at: string;
  event: "added" | "changed" | "happened";
  item_id: string;
  kind: MemoryKind;
  subject: string;
  content: string;
  version: number;
  reason: string;
  source: string;
};
export type MemoryFilters = {
  q?: string;
  kind?: MemoryKind | null;
  pinned?: boolean | null;
  entity?: string | null;
  learnedFrom?: string | null;
  learnedTo?: string | null;
  happenedFrom?: string | null;
  happenedTo?: string | null;
  limit?: number;
};
export type Procedure = {
  id: string;
  name: string;
  description: string;
  steps: string[];
  version: number;
  created_at: string;
  updated_at: string;
};
export type ProcedureDetail = Procedure & {
  versions: { version: number; name: string; description: string; steps: string[]; created_at: string }[];
};
export type ProcedureInput = { name: string; description: string; steps: string[] };
export type ImportResult = { created: number; updated: number; unchanged: number; skipped: number; procedures: number };
export const FORGET_ALL_PHRASE = "DELETE ALL MEMORIES";

const M = "/api/v1/memory";

export async function bytesToBase64(buf: ArrayBuffer): Promise<string> {
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

export const memory = {
  list: (f: MemoryFilters = {}) =>
    api<MemoryList>(
      `${M}/items${qs({
        q: f.q,
        kind: f.kind,
        pinned: f.pinned,
        entity: f.entity,
        learned_from: f.learnedFrom,
        learned_to: f.learnedTo,
        happened_from: f.happenedFrom,
        happened_to: f.happenedTo,
        limit: f.limit,
      })}`,
    ),
  get: (id: string) => api<MemoryDetail>(`${M}/items/${encodeURIComponent(id)}`),
  create: (body: {
    kind: MemoryKind;
    subject: string;
    content: string;
    importance?: number;
    pinned?: boolean;
    happened_on?: string | null;
    entities?: EntityInput[];
  }) => api<MemoryItem>(`${M}/items`, { method: "POST", body: JSON.stringify(body) }),
  update: (
    id: string,
    body: Partial<Pick<MemoryItem, "subject" | "content" | "importance" | "pinned" | "happened_on">> & {
      clear_happened_on?: boolean;
      entities?: EntityInput[];
    },
  ) => api<MemoryItem>(`${M}/items/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(body) }),
  entities: () => api<MemoryEntity[]>(`${M}/entities`),
  graph: () => api<MemoryGraph>(`${M}/graph`),
  timeline: (before?: string | null) =>
    api<{ entries: TimelineEntry[]; next_before: string | null }>(`${M}/timeline${qs({ before, limit: 50 })}`),
  remove: (id: string) => api<void>(`${M}/items/${encodeURIComponent(id)}`, { method: "DELETE" }),
  stats: () => api<MemoryStats>(`${M}/stats`),
  reindex: () => api<{ embedded: number }>(`${M}/reindex`, { method: "POST" }),
  episodes: (q: string) => api<Episode[]>(`${M}/episodes${qs({ q, limit: 30 })}`),
  forgetAll: () =>
    api<{ memories: number; procedures: number }>(`${M}/forget-all`, {
      method: "POST",
      body: JSON.stringify({ confirm: FORGET_ALL_PHRASE }),
    }),
  procedures: () => api<Procedure[]>(`${M}/procedures`),
  procedure: (id: string) => api<ProcedureDetail>(`${M}/procedures/${encodeURIComponent(id)}`),
  createProcedure: (body: ProcedureInput) =>
    api<Procedure>(`${M}/procedures`, { method: "POST", body: JSON.stringify(body) }),
  updateProcedure: (id: string, body: ProcedureInput) =>
    api<Procedure>(`${M}/procedures/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body) }),
  removeProcedure: (id: string) => api<void>(`${M}/procedures/${encodeURIComponent(id)}`, { method: "DELETE" }),
  /** Returns the encrypted file and its suggested name. The passphrase never leaves this request. */
  async exportFile(passphrase: string): Promise<{ blob: Blob; filename: string }> {
    const init = { method: "POST", body: JSON.stringify({ passphrase }) };
    let res = await raw(`${M}/export`, init);
    if (res.status === 401 && (await refreshSession())) res = await raw(`${M}/export`, init);
    if (!res.ok) throw new ApiError(await toProblem(res));
    const match = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "");
    return { blob: await res.blob(), filename: match?.[1] ?? "jarvis-memory.jmem" };
  },
  async importFile(file: Blob, passphrase: string): Promise<ImportResult> {
    const data = await bytesToBase64(await file.arrayBuffer());
    return api<ImportResult>(`${M}/import`, { method: "POST", body: JSON.stringify({ passphrase, data }) });
  },
};

// ------------------------------------------------------------------ agents (Phase 6)

export type AgentStatus = "live" | "limited" | "planned";
export type AgentTool = { name: string; description: string; level: number; available: boolean; blocked: string | null };
export type Agent = {
  name: string;
  title: string;
  description: string;
  status: AgentStatus;
  note: string;
  max_level: number;
  tools: AgentTool[];
};
export type RunStatus = "planning" | "running" | "waiting_approval" | "completed" | "failed" | "cancelled";
export type StepStatus = "pending" | "running" | "waiting_approval" | "done" | "failed" | "skipped" | "cancelled";
export type ToolCallRecord = {
  agent: string;
  tool: string;
  arguments: Record<string, unknown>;
  level: number;
  decision: "allow" | "approval" | "deny";
  reason: string;
  ok: boolean;
  approval_id?: string;
};
export type AgentStep = {
  id: string;
  key: string;
  agent: string;
  handled_by: string | null;
  task: string;
  depends_on: string[];
  status: StepStatus;
  attempts: number;
  output: { summary?: string; result?: string; handoff?: string } | null;
  tool_calls: ToolCallRecord[];
  model_ref: string | null;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
};
export type ApprovalStatus =
  | "pending"
  | "approved"
  | "rejected"
  | "expired"
  | "executing"
  | "executed"
  | "failed"
  | "cancelled";
export type Approval = {
  id: string;
  run_id: string | null;
  step_id: string | null;
  agent: string;
  tool: string;
  arguments: Record<string, unknown>;
  level: number;
  summary: string;
  needs_code: boolean;
  confirm_code: string | null;
  status: ApprovalStatus;
  result: Record<string, unknown> | null;
  created_at: string;
  expires_at: string;
  decided_at: string | null;
};
export type ReviewVerdict = { approved: boolean | null; issues: string[]; notes: string; steps: string[] };
export type AgentRun = {
  id: string;
  goal: string;
  status: RunStatus;
  plan_source: "model" | "fallback" | null;
  result: string | null;
  review: Record<string, ReviewVerdict> | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  agents: string[];
  resumed_count: number;
  last_resumed_at: string | null;
  /** Set when the run works on a workspace project's files (Phase 8). */
  project_id?: string | null;
};
export type AgentRunDetail = AgentRun & { steps: AgentStep[]; approvals: Approval[] };

export const agents = {
  list: () => api<Agent[]>("/api/v1/agents"),
  runs: (limit = 30, projectId?: string) =>
    api<{ items: AgentRun[] }>(`/api/v1/agents/runs${qs({ limit, project_id: projectId })}`),
  run: (id: string) => api<AgentRunDetail>(`/api/v1/agents/runs/${id}`),
  start: (goal: string, modelRef?: string | null, projectId?: string | null) =>
    api<AgentRun>("/api/v1/agents/runs", {
      method: "POST",
      body: JSON.stringify({
        goal,
        ...(modelRef ? { model_ref: modelRef } : {}),
        ...(projectId ? { project_id: projectId } : {}),
      }),
    }),
  cancel: (id: string) => api<AgentRun>(`/api/v1/agents/runs/${id}/cancel`, { method: "POST" }),
};

export const approvals = {
  list: (state: "pending" | "all" = "pending") =>
    api<{ items: Approval[]; pending: number }>(`/api/v1/approvals${qs({ state })}`),
  approve: (id: string, confirm?: string) =>
    api<Approval>(`/api/v1/approvals/${id}/approve`, {
      method: "POST",
      body: JSON.stringify(confirm ? { confirm } : {}),
    }),
  reject: (id: string) => api<Approval>(`/api/v1/approvals/${id}/reject`, { method: "POST" }),
};
