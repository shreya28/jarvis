import { describe, expect, it } from "vitest";
import {
  automationText,
  calendarOutcome,
  daysUntil,
  dueText,
  eventProblem,
  localInputToIso,
  type Prefs,
} from "@/lib/productivity";

const PREFS: Prefs = {
  work_start: "09:00",
  work_end: "18:00",
  work_days: [0, 1, 2, 3, 4],
  daily_briefing: false,
  briefing_time: "08:00",
  weekly_summary: false,
  weekly_day: 6,
  weekly_time: "18:00",
  deadline_alerts: false,
  deadline_days: 3,
};

describe("productivity helpers", () => {
  it("explains every Google redirect outcome", () => {
    expect(calendarOutcome(null)).toBeNull();
    expect(calendarOutcome("connected")?.tone).toBe("success");
    for (const code of ["denied", "scopes", "no-refresh", "expired", "failed", "odd"]) {
      expect(calendarOutcome(code)?.tone).toBe("warning");
    }
    expect(calendarOutcome("scopes")?.text).toMatch(/calendar box ticked/);
  });

  it("words due dates without guessing", () => {
    expect(dueText(null)).toBeNull();
    expect(dueText(0)).toBe("Due today");
    expect(dueText(1)).toBe("Due tomorrow");
    expect(dueText(4)).toBe("Due in 4 days");
    expect(dueText(-1)).toBe("1 day overdue");
    expect(dueText(-3)).toBe("3 days overdue");
  });

  it("counts days in the local calendar", () => {
    const today = new Date(2027, 0, 1, 23, 30);
    expect(daysUntil("2027-01-01", today)).toBe(0);
    expect(daysUntil("2027-01-03", today)).toBe(2);
    expect(daysUntil("2026-12-31", today)).toBe(-1);
    expect(daysUntil(null, today)).toBeNull();
  });

  it("keeps the browser's offset on local times", () => {
    const iso = localInputToIso("2027-01-04T15:00");
    expect(iso).toMatch(/^2027-01-04T15:00:00[+-]\d{2}:\d{2}$/);
    expect(new Date(iso).getHours()).toBe(15);
  });

  it("checks an event the way the API does", () => {
    const ok = { summary: "Review", start: "2027-01-04T10:00", end: "2027-01-04T11:00", attendees: [] };
    expect(eventProblem(ok)).toBeNull();
    expect(eventProblem({ ...ok, summary: " " })).toMatch(/title/);
    expect(eventProblem({ ...ok, end: ok.start })).toMatch(/end after/);
    expect(eventProblem({ ...ok, attendees: ["asha@example.com", "nope"] })).toMatch(/“nope”/);
  });

  it("states exactly which automations will run", () => {
    expect(automationText(PREFS)).toEqual([]);
    expect(
      automationText({ ...PREFS, daily_briefing: true, weekly_summary: true, deadline_alerts: true, briefing_time: "07:30" }),
    ).toEqual([
      "A briefing notification every day after 07:30.",
      "A weekly summary every Sun after 18:00.",
      "A deadline alert each day for anything due in the next 3 day(s).",
    ]);
  });
});
