import { api } from "@/lib/api";

/** Background intelligence (Phase 18, ADR 0019): monitors you configure; all start switched off. */
export type Kind =
  | "briefing"
  | "email"
  | "github"
  | "projects"
  | "deadlines"
  | "internships"
  | "budget"
  | "followups"
  | "website";
export type Source = "mail" | "github" | "calendar" | "finance" | "career" | "web";
export type Delivery = "notify" | "feed";
export type RunStatus = "ok" | "error" | "skipped";

export type KindInfo = {
  kind: Kind;
  title: string;
  description: string;
  sources: Source[];
  daily: boolean;
  min_minutes: number;
  max_minutes: number;
  default_minutes: number;
  single: boolean;
  needs: string | null;
  defaults: Record<string, unknown>;
};

export type Monitor = {
  id: string;
  kind: Kind;
  kind_title: string;
  name: string;
  enabled: boolean;
  daily: boolean;
  every_minutes: number;
  delivery: Delivery;
  config: Record<string, unknown>;
  sources: Source[];
  missing_access: Source[];
  needs: string | null;
  created_by: string;
  next_run_at: string | null;
  last_run_at: string | null;
  last_status: RunStatus | null;
  last_message: string | null;
  failures: number;
  running: boolean;
};

export type RunItem = { title: string; body: string; link: string | null; level: string };
export type Run = {
  id: string;
  monitor_id: string;
  trigger: "schedule" | "manual";
  status: RunStatus;
  message: string;
  found: number;
  notified: number;
  held: number;
  items: RunItem[];
  started_at: string;
  finished_at: string;
};
export type FeedItem = RunItem & { monitor: string; kind: Kind; at: string };

export type Prefs = { background: boolean; sources: Record<Source, boolean>; agents_may_propose: boolean };
export type Overview = {
  background: boolean;
  monitors: number;
  enabled: number;
  failing: number;
  quiet_hours: { enabled: boolean; start: string; end: string };
  timezone: string;
  in_quiet_hours: boolean;
  quiet_until: string | null;
};

export type MonitorPatch = Partial<Pick<Monitor, "name" | "enabled" | "every_minutes" | "delivery">> & {
  config?: Record<string, unknown>;
};

const P = "/api/v1/proactive";
const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });
const id = (v: string) => encodeURIComponent(v);

export const proactive = {
  overview: () => api<Overview>(`${P}/overview`),
  kinds: () => api<KindInfo[]>(`${P}/kinds`),
  prefs: () => api<Prefs>(`${P}/prefs`),
  savePrefs: (body: Partial<Omit<Prefs, "sources">> & { sources?: Partial<Record<Source, boolean>> }) =>
    api<Prefs>(`${P}/prefs`, { method: "PATCH", ...json(body) }),
  monitors: () => api<Monitor[]>(`${P}/monitors`),
  create: (body: { kind: Kind; name?: string; every_minutes?: number; delivery?: Delivery; config?: Record<string, unknown> }) =>
    api<Monitor>(`${P}/monitors`, { method: "POST", ...json(body) }),
  update: (monitorId: string, body: MonitorPatch) => api<Monitor>(`${P}/monitors/${id(monitorId)}`, { method: "PATCH", ...json(body) }),
  remove: (monitorId: string) => api<void>(`${P}/monitors/${id(monitorId)}`, { method: "DELETE" }),
  runNow: (monitorId: string) => api<Run>(`${P}/monitors/${id(monitorId)}/run`, { method: "POST" }),
  runs: (monitorId: string) => api<Run[]>(`${P}/monitors/${id(monitorId)}/runs`),
  feed: () => api<FeedItem[]>(`${P}/feed`),
};

export const SOURCE_TEXT: Record<Source, { label: string; detail: string }> = {
  mail: { label: "Mail (Gmail)", detail: "Messages JARVIS has synced from Gmail" },
  github: { label: "GitHub", detail: "Workflow runs, pull requests and security alerts through your GitHub App" },
  calendar: { label: "Google Calendar", detail: "Today's events, for the briefing" },
  finance: { label: "Finance", detail: "Budgets and spending from statements you imported" },
  career: { label: "Career", detail: "Saved internships and public company job boards" },
  web: { label: "Websites", detail: "Public pages you ask JARVIS to watch" },
};
export const SOURCE_ORDER: Source[] = ["mail", "github", "calendar", "finance", "career", "web"];

const STEPS = [15, 30, 60, 120, 180, 360, 720, 1440, 2880, 4320, 10080];

/** "every 15 min", "every 2 h", "every day", "every 3 days", "every week". */
export function everyText(minutes: number): string {
  if (minutes < 60) return `every ${minutes} min`;
  if (minutes < 1440) return minutes === 60 ? "every hour" : `every ${minutes / 60} h`;
  if (minutes === 1440) return "every day";
  if (minutes === 10080) return "every week";
  return `every ${minutes / 1440} days`;
}

/** The frequency choices a kind allows (always including its current value). */
export function frequencyOptions(k: Pick<KindInfo, "min_minutes" | "max_minutes">, current?: number): number[] {
  const out = STEPS.filter((m) => m >= k.min_minutes && m <= k.max_minutes);
  if (current && !out.includes(current)) out.push(current);
  return out.sort((a, b) => a - b);
}

export function scheduleText(m: Pick<Monitor, "daily" | "every_minutes" | "config">): string {
  if (m.daily) return `daily at ${String(m.config.time ?? "08:00")}`;
  return everyText(m.every_minutes);
}

export const STATUS_TONE: Record<RunStatus, "success" | "danger" | "warning"> = {
  ok: "success",
  error: "danger",
  skipped: "warning",
};
export const STATUS_TEXT: Record<RunStatus, string> = { ok: "OK", error: "Failed", skipped: "Skipped" };

/** A website monitor's URL must be http(s) and carry no user name or password. */
export function websiteProblem(url: string): string | null {
  const v = url.trim();
  if (!v) return "Enter the page's address.";
  let u: URL;
  try {
    u = new URL(v);
  } catch {
    return "That is not a web address.";
  }
  if (u.protocol !== "http:" && u.protocol !== "https:") return "Use an http:// or https:// address.";
  if (u.username || u.password) return "Leave the user name and password out of the address.";
  return null;
}

export function deliveryText(m: Pick<Monitor, "delivery">): string {
  return m.delivery === "notify" ? "notifies you" : "keeps results on this page";
}

export function whenText(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
