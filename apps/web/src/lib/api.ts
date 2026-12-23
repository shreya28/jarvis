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
