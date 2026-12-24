import { describe, expect, it } from "vitest";
import type { ProviderBreaker, Reliability } from "@/lib/api";
import { breakerLabel, reliabilitySummary, telemetryLabel } from "./reliability-utils";

const breaker = (over: Partial<ProviderBreaker> = {}): ProviderBreaker => ({
  name: "ollama",
  label: "Ollama (local)",
  configured: true,
  state: "closed",
  recent_failures: 0,
  threshold: 3,
  retry_in_seconds: 0,
  last_error: null,
  times_opened: 0,
  total_failures: 0,
  total_successes: 0,
  ...over,
});

const status = (over: Partial<Reliability> = {}): Reliability => ({
  status: "ok",
  services: [
    { name: "postgres", status: "ok", latency_ms: 2 },
    { name: "redis", status: "ok", latency_ms: 1 },
  ],
  providers: [breaker(), breaker({ name: "gemini", label: "Google Gemini", configured: false })],
  agents: {
    active_runs: 0,
    waiting_approval: 0,
    resumed_24h: 0,
    gave_up_24h: 0,
    interrupted_actions_24h: 0,
    lease_seconds: 30,
    sweep_seconds: 10,
    max_resumes: 3,
    worker: "host:1:abc",
  },
  telemetry_exporters: [],
  trace_id: null,
  ...over,
});

describe("breakerLabel", () => {
  it("explains each state in plain words", () => {
    expect(breakerLabel(breaker()).label).toBe("Working");
    expect(breakerLabel(breaker({ recent_failures: 2 })).detail).toBe("2 recent failures; paused after 3.");
    const paused = breakerLabel(breaker({ state: "open", retry_in_seconds: 12.2 }));
    expect(paused).toMatchObject({ label: "Paused", tone: "warning" });
    expect(paused.detail).toContain("tries again in 13 s");
    expect(breakerLabel(breaker({ state: "half_open" })).label).toBe("Trying again");
    expect(breakerLabel(breaker({ configured: false, state: "open" })).label).toBe("Not set up");
  });
});

describe("reliabilitySummary", () => {
  it("says everything works, or names what does not", () => {
    expect(reliabilitySummary(status())).toBe("Everything is working.");
    const bad = status({
      services: [
        { name: "postgres", status: "ok", latency_ms: 2 },
        { name: "redis", status: "down", error: "ConnectionError" },
      ],
      providers: [breaker({ state: "open" }), breaker({ name: "xai", label: "xAI", configured: false, state: "open" })],
    });
    expect(reliabilitySummary(bad)).toBe("Cache & events (Redis) is down; Ollama (local) paused.");
  });
});

describe("telemetryLabel", () => {
  it("is honest about where traces go", () => {
    expect(telemetryLabel([])).toContain("stay inside JARVIS");
    expect(telemetryLabel(["otlp:http://127.0.0.1:4318", "console"])).toBe(
      "Traces are sent to: http://127.0.0.1:4318, the API log.",
    );
  });
});
