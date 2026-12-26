import { api, ApiError, raw, toProblem } from "@/lib/api";

/** Computer use (Phase 10, ADR 0011): the owner's switch, the emergency stop and the action log. */

export type ComputerSession = {
  id: string;
  status: "active" | "ended";
  started_at: string;
  last_action_at: string;
  ended_at: string | null;
  end_reason: string | null;
  actions: number;
};

export type ComputerStatus = {
  enabled: boolean;
  session: ComputerSession | null;
  browser_open: boolean;
  windows: { handle: number; app: string }[];
  desktop_available: boolean;
  desktop_note: string;
  apps: { key: string; title: string }[];
  project_id: string | null;
  idle_minutes: number;
};

export type Check = { check: string; ok: boolean };

export type ComputerAction = {
  id: string;
  session_id: string | null;
  run_id: string | null;
  actor: string;
  tool: string;
  target: "browser" | "desktop" | "files" | "command" | string;
  arguments: Record<string, unknown>;
  level: number;
  status: "done" | "failed" | "refused";
  summary: string;
  observation: Record<string, unknown> | null;
  verified: boolean | null;
  verification: { checks?: Check[]; note?: string } | null;
  screenshot: boolean;
  error: string | null;
  created_at: string;
};

const C = "/api/v1/computer";

export const computer = {
  status: () => api<ComputerStatus>(`${C}/status`),
  setEnabled: (enabled: boolean) =>
    api<ComputerStatus>(`${C}/settings`, { method: "PUT", body: JSON.stringify({ enabled }) }),
  stop: () => api<ComputerStatus>(`${C}/stop`, { method: "POST" }),
  actions: (limit = 100) => api<ComputerAction[]>(`${C}/actions?limit=${limit}`),
  /** Screenshots need the owner's token, so they are fetched and shown as object URLs. */
  async screenshot(actionId: string): Promise<string> {
    const res = await raw(`${C}/actions/${actionId}/screenshot`);
    if (!res.ok) throw new ApiError(await toProblem(res));
    return URL.createObjectURL(await res.blob());
  },
};

export const LEVEL_LABEL: Record<number, string> = {
  1: "L1 · read-only",
  2: "L2 · reversible",
  3: "L3 · approved",
  4: "L4 · confirmed with code",
};

export const TARGET_LABEL: Record<string, string> = {
  browser: "Browser",
  desktop: "Desktop",
  files: "Files",
  command: "Command",
};

/** What the result of an action says, in the owner's words. Never claims more than was checked. */
export function outcome(a: Pick<ComputerAction, "status" | "verified">): {
  label: string;
  tone: "success" | "danger" | "warning" | "neutral";
} {
  if (a.status === "refused") return { label: "Refused", tone: "warning" };
  if (a.status === "failed") return { label: "Failed", tone: "danger" };
  if (a.verified === true) return { label: "Done · verified", tone: "success" };
  if (a.verified === false) return { label: "Done · check failed", tone: "danger" };
  return { label: "Done · not checked", tone: "neutral" };
}

export function sessionLine(s: ComputerStatus): string {
  if (!s.enabled) return "Off. JARVIS will not operate the browser or the desktop.";
  if (!s.session || s.session.status === "ended")
    return `On. No session running; one starts with the next action and ends after ${s.idle_minutes} minutes idle.`;
  const n = s.session.actions;
  return `On. Session running: ${n} action${n === 1 ? "" : "s"} so far.`;
}

/** The emergency-stop hook the JARVIS desktop app exposes through its preload (window.jarvisDesktop). */
export type DesktopBridge = {
  isDesktop: true;
  platform: string;
  onEmergencyStop: (cb: () => void) => () => void;
};

export function desktopBridge(): DesktopBridge | null {
  if (typeof window === "undefined") return null;
  const b = (window as unknown as { jarvisDesktop?: DesktopBridge }).jarvisDesktop;
  return b && b.isDesktop === true && typeof b.onEmergencyStop === "function" ? b : null;
}
