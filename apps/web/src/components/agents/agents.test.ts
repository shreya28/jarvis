import { describe, expect, it } from "vitest";
import { expiresIn, handledByLabel, isActive, levelOf, runSummary, stepDuration, waves } from "@/components/agents/agent-utils";

describe("waves", () => {
  it("puts independent steps in one parallel stage and dependents after them", () => {
    const steps = [
      { key: "s1", depends_on: [] },
      { key: "s2", depends_on: [] },
      { key: "s3", depends_on: ["s1", "s2"] },
      { key: "s4", depends_on: ["s3"] },
    ];
    expect(waves(steps)).toEqual([["s1", "s2"], ["s3"], ["s4"]]);
  });

  it("ignores unknown dependencies and does not loop on a cycle", () => {
    expect(waves([{ key: "a", depends_on: ["zzz"] }])).toEqual([["a"]]);
    expect(
      waves([
        { key: "a", depends_on: ["b"] },
        { key: "b", depends_on: ["a"] },
      ]),
    ).toEqual([["a", "b"]]);
    expect(waves([])).toEqual([]);
  });
});

describe("labels", () => {
  const titles = { research: "Research Agent", core: "Core Agent" };

  it("shows a recovery handoff", () => {
    expect(handledByLabel({ agent: "research", handled_by: "core" }, titles)).toBe("Research Agent → Core Agent");
    expect(handledByLabel({ agent: "research", handled_by: null }, titles)).toBe("Research Agent");
    expect(handledByLabel({ agent: "travel", handled_by: null }, titles)).toBe("travel");
  });

  it("describes levels, durations, expiry and runs", () => {
    expect(levelOf(4).short).toBe("L4");
    expect(levelOf(3).tone).toBe("warning");
    expect(levelOf(9).label).toBe("Level 9");
    expect(stepDuration({ started_at: "2026-12-24T10:00:00Z", finished_at: "2026-12-24T10:00:02.5Z" })).toBe("2.5 s");
    expect(stepDuration({ started_at: "2026-12-24T10:00:00Z", finished_at: "2026-12-24T10:00:00.2Z" })).toBe("under 1 s");
    expect(stepDuration({ started_at: null, finished_at: null })).toBeNull();
    const now = Date.parse("2026-12-24T10:00:00Z");
    expect(expiresIn({ expires_at: "2026-12-24T10:30:00Z" }, now)).toBe("expires in 30 min");
    expect(expiresIn({ expires_at: "2026-12-25T10:00:00Z" }, now)).toBe("expires in 24 h");
    expect(expiresIn({ expires_at: "2026-12-24T09:00:00Z" }, now)).toBe("expired");
    expect(runSummary({ agents: ["research", "core"] }, titles)).toBe("Research Agent · Core Agent");
    expect(runSummary({ agents: [] }, titles)).toBe("Planning…");
    expect(isActive("running")).toBe(true);
    expect(isActive("waiting_approval")).toBe(false);
  });
});
