import type { BadgeTone } from "@/components/ui";
import type { ProviderBreaker, Reliability } from "@/lib/api";

export const SERVICE_LABELS: Record<string, string> = {
  postgres: "Database (PostgreSQL)",
  redis: "Cache & events (Redis)",
};

/** Plain-language state of a model provider's circuit breaker. */
export function breakerLabel(b: ProviderBreaker): { label: string; tone: BadgeTone; detail: string } {
  if (!b.configured) return { label: "Not set up", tone: "neutral", detail: "No API key in your .env file." };
  if (b.state === "open") {
    const wait = Math.max(1, Math.ceil(b.retry_in_seconds));
    return {
      label: "Paused",
      tone: "warning",
      detail: `Failed ${b.threshold} times in a row, so JARVIS skips it and uses your fallback models. It tries again in ${wait} s.`,
    };
  }
  if (b.state === "half_open")
    return { label: "Trying again", tone: "accent", detail: "The next request is a test: one success un-pauses it." };
  if (b.recent_failures > 0)
    return {
      label: "Working",
      tone: "success",
      detail: `${b.recent_failures} recent failure${b.recent_failures === 1 ? "" : "s"}; paused after ${b.threshold}.`,
    };
  return { label: "Working", tone: "success", detail: "No recent failures." };
}

/** One-line summary for the header of the section. */
export function reliabilitySummary(r: Reliability): string {
  const down = r.services.filter((s) => s.status !== "ok").map((s) => SERVICE_LABELS[s.name] ?? s.name);
  const paused = r.providers.filter((p) => p.configured && p.state !== "closed").map((p) => p.label);
  const parts: string[] = [];
  if (down.length) parts.push(`${down.join(" and ")} ${down.length === 1 ? "is" : "are"} down`);
  if (paused.length) parts.push(`${paused.join(", ")} paused`);
  return parts.length ? parts.join("; ") + "." : "Everything is working.";
}

export function telemetryLabel(exporters: string[]): string {
  if (!exporters.length) return "Traces stay inside JARVIS (no collector set). Trace ids appear in the API log.";
  return `Traces are sent to: ${exporters.map((e) => (e === "console" ? "the API log" : e.replace(/^otlp:/, ""))).join(", ")}.`;
}
