import type { AgentRun, AgentStatus, AgentStep, Approval, RunStatus, StepStatus } from "@/lib/api";
import type { BadgeTone } from "@/components/ui";

/** Permission levels, as the gateway enforces them. */
export const LEVELS: Record<number, { short: string; label: string; tone: BadgeTone }> = {
  1: { short: "L1", label: "Read-only", tone: "neutral" },
  2: { short: "L2", label: "Reversible change", tone: "accent" },
  3: { short: "L3", label: "Destructive: needs your approval", tone: "warning" },
  4: { short: "L4", label: "Money or external: needs approval and a typed code", tone: "danger" },
};

export function levelOf(n: number) {
  return LEVELS[n] ?? { short: `L${n}`, label: `Level ${n}`, tone: "neutral" as BadgeTone };
}

export const AGENT_STATUS: Record<AgentStatus, { label: string; tone: BadgeTone; hint: string }> = {
  live: { label: "Live", tone: "success", hint: "Its tools work now." },
  limited: { label: "Limited", tone: "accent", hint: "Works with what exists so far." },
  planned: { label: "Not connected", tone: "neutral", hint: "Its integration is not built yet; its tools are refused." },
};

export const RUN_STATUS: Record<RunStatus, { label: string; tone: BadgeTone }> = {
  planning: { label: "Planning", tone: "accent" },
  running: { label: "Working", tone: "accent" },
  waiting_approval: { label: "Waiting for you", tone: "warning" },
  completed: { label: "Done", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export const STEP_STATUS: Record<StepStatus, { label: string; tone: BadgeTone }> = {
  pending: { label: "Queued", tone: "neutral" },
  running: { label: "Working", tone: "accent" },
  waiting_approval: { label: "Waiting for you", tone: "warning" },
  done: { label: "Done", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  skipped: { label: "Skipped", tone: "neutral" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export function isActive(status: RunStatus): boolean {
  return status === "planning" || status === "running";
}

/**
 * Group steps into waves: each wave holds the steps whose dependencies are all in earlier waves.
 * Steps in one wave run in parallel. Unknown dependencies are ignored, so a bad plan still renders.
 */
export function waves(steps: Pick<AgentStep, "key" | "depends_on">[]): string[][] {
  const keys = new Set(steps.map((s) => s.key));
  const placed = new Map<string, number>();
  const out: string[][] = [];
  let remaining = [...steps];
  while (remaining.length) {
    const ready = remaining.filter((s) => s.depends_on.every((d) => !keys.has(d) || placed.has(d)));
    const wave = ready.length ? ready : remaining; // a cycle: place the rest rather than loop forever
    out.push(wave.map((s) => s.key));
    wave.forEach((s) => placed.set(s.key, out.length - 1));
    remaining = remaining.filter((s) => !placed.has(s.key));
  }
  return out;
}

/** "Research Agent → Core Agent" when a failed agent's task was taken over. */
export function handledByLabel(step: Pick<AgentStep, "agent" | "handled_by">, titles: Record<string, string>): string {
  const t = (n: string) => titles[n] ?? n;
  return step.handled_by && step.handled_by !== step.agent ? `${t(step.agent)} → ${t(step.handled_by)}` : t(step.agent);
}

export function stepDuration(step: Pick<AgentStep, "started_at" | "finished_at">): string | null {
  if (!step.started_at || !step.finished_at) return null;
  const ms = new Date(step.finished_at).getTime() - new Date(step.started_at).getTime();
  return ms < 1000 ? "under 1 s" : `${(ms / 1000).toFixed(1)} s`;
}

/** How long an approval stays valid, in plain words. */
export function expiresIn(a: Pick<Approval, "expires_at">, now: number = Date.now()): string {
  const mins = Math.round((new Date(a.expires_at).getTime() - now) / 60000);
  if (mins <= 0) return "expired";
  if (mins < 60) return `expires in ${mins} min`;
  return `expires in ${Math.round(mins / 60)} h`;
}

export function runSummary(run: Pick<AgentRun, "agents">, titles: Record<string, string>): string {
  if (!run.agents.length) return "Planning…";
  return run.agents.map((a) => titles[a] ?? a).join(" · ");
}
