import { describe, expect, it } from "vitest";
import { parseSteps } from "@/components/memory/procedures-panel";
import { sourceLabel } from "@/components/memory/memory-view";

describe("parseSteps", () => {
  it("splits lines, strips numbering and bullets, drops blanks", () => {
    expect(parseSteps("1. Check calendar\n\n- List wins\n  2) Plan next week  \n•  Rest")).toEqual([
      "Check calendar",
      "List wins",
      "Plan next week",
      "Rest",
    ]);
    expect(parseSteps("   \n\n")).toEqual([]);
  });
});

describe("sourceLabel", () => {
  it("says where a memory came from", () => {
    expect(sourceLabel({ source: "conversation" })).toBe("Learned from a conversation");
    expect(sourceLabel({ source: "import" })).toBe("Imported");
    expect(sourceLabel({ source: "manual" })).toBe("Added by you");
  });
});

import { dayLabel, groupByMonth, learnedRange, parseEntityNames, radialLayout } from "@/components/memory/memory-utils";
import type { TimelineEntry } from "@/lib/api";

describe("parseEntityNames", () => {
  it("splits names, drops blanks and repeats, types new names from the kind", () => {
    expect(parseEntityNames(" Priya , delhi,, priya ,x", "person")).toEqual([
      { name: "Priya", type: "person" },
      { name: "delhi", type: "person" },
    ]);
    expect(parseEntityNames("JARVIS", "project")).toEqual([{ name: "JARVIS", type: "project" }]);
    expect(parseEntityNames("Gym", "fact")).toEqual([{ name: "Gym", type: "thing" }]);
  });
  it("keeps the type and relation of names already linked", () => {
    const existing = [{ id: "1", name: "Priya", type: "person" as const, relation: "sister" }];
    expect(parseEntityNames("priya, Delhi", "fact", existing)).toEqual([
      { name: "Priya", type: "person", relation: "sister" },
      { name: "Delhi", type: "thing" },
    ]);
  });
  it("links at most six", () => {
    expect(parseEntityNames("aa,bb,cc,dd,ee,ff,gg,hh", "fact")).toHaveLength(6);
  });
});

describe("learnedRange", () => {
  const today = new Date("2026-12-24T10:00:00Z");
  it("turns a window into inclusive day bounds", () => {
    expect(learnedRange("any", today)).toEqual({ learnedFrom: null, learnedTo: null });
    expect(learnedRange("week", today)).toEqual({ learnedFrom: "2026-12-18", learnedTo: null });
    expect(learnedRange("month", today)).toEqual({ learnedFrom: "2026-11-25", learnedTo: null });
    expect(learnedRange("older", today)).toEqual({ learnedFrom: null, learnedTo: "2025-12-24" });
  });
});

describe("timeline helpers", () => {
  const e = (at: string): TimelineEntry => ({
    at,
    event: "added",
    item_id: at,
    kind: "fact",
    subject: "s",
    content: "c",
    version: 1,
    reason: "",
    source: "manual",
  });
  it("groups newest-first entries by month", () => {
    const groups = groupByMonth([e("2026-12-20T10:00:00Z"), e("2026-12-01T00:00:00Z"), e("2026-11-30T23:00:00Z")]);
    expect(groups.map((g) => [g.month, g.entries.length])).toEqual([
      ["December 2026", 2],
      ["November 2026", 1],
    ]);
  });
  it("shows calendar days without a time-zone shift", () => {
    expect(dayLabel("2027-03-14")).toBe("14 Mar 2027");
    expect(dayLabel("2027-03-14T00:00:00Z")).toBe("14 Mar 2027");
  });
  it("places nodes evenly on a circle, first at the top", () => {
    const pts = radialLayout(4, 100, 200, 200);
    expect(pts).toEqual([
      { x: 200, y: 100 },
      { x: 300, y: 200 },
      { x: 200, y: 300 },
      { x: 100, y: 200 },
    ]);
    expect(radialLayout(0, 100, 0, 0)).toEqual([]);
  });
});
