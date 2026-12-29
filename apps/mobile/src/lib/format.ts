export function relativeTime(iso: string, now: number = Date.now()): string {
  const diff = Math.round((now - new Date(iso).getTime()) / 1000);
  if (Number.isNaN(diff)) return "";
  const abs = Math.abs(diff);
  const future = diff < 0;
  const say = (n: number, unit: string) => {
    const s = `${n} ${unit}${n === 1 ? "" : "s"}`;
    return future ? `in ${s}` : `${s} ago`;
  };
  if (abs < 45) return future ? "in a moment" : "just now";
  if (abs < 3600) return say(Math.round(abs / 60), "minute");
  if (abs < 86400) return say(Math.round(abs / 3600), "hour");
  if (abs < 86400 * 30) return say(Math.round(abs / 86400), "day");
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

export const RUN_STATUS_LABELS: Record<string, string> = {
  pending: "Waiting",
  queued: "Queued",
  planning: "Planning",
  running: "Running",
  waiting_approval: "Needs approval",
  completed: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
};

export function runStatusLabel(status: string): string {
  return RUN_STATUS_LABELS[status] ?? status.replace(/_/g, " ");
}

export function isActiveRun(status: string): boolean {
  return ["pending", "queued", "planning", "running", "waiting_approval"].includes(status);
}

/** A due date the owner can type: YYYY-MM-DD, a real date. Empty means none. */
export function checkDueDate(input: string): { ok: true; value: string | null } | { ok: false; reason: string } {
  const v = input.trim();
  if (!v) return { ok: true, value: null };
  if (!/^\d{4}-\d{2}-\d{2}$/.test(v)) return { ok: false, reason: "Write the date as YYYY-MM-DD, e.g. 2027-01-15." };
  const d = new Date(`${v}T00:00:00Z`);
  if (Number.isNaN(d.getTime()) || d.toISOString().slice(0, 10) !== v) return { ok: false, reason: "That date does not exist." };
  return { ok: true, value: v };
}

export const LEVEL_LABELS: Record<number, string> = {
  1: "Read only",
  2: "Changes your data",
  3: "Acts outside JARVIS",
  4: "High impact",
};
