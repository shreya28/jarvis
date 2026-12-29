import { describe, expect, it } from "vitest";
import { deliveryText, everyText, frequencyOptions, scheduleText, websiteProblem } from "@/lib/proactive";

describe("monitor frequency", () => {
  it("reads naturally", () => {
    expect(everyText(15)).toBe("every 15 min");
    expect(everyText(60)).toBe("every hour");
    expect(everyText(360)).toBe("every 6 h");
    expect(everyText(1440)).toBe("every day");
    expect(everyText(4320)).toBe("every 3 days");
    expect(everyText(10080)).toBe("every week");
  });
  it("offers only what the kind allows, keeping the current value", () => {
    expect(frequencyOptions({ min_minutes: 360, max_minutes: 1440 })).toEqual([360, 720, 1440]);
    expect(frequencyOptions({ min_minutes: 15, max_minutes: 1440 }, 90)).toContain(90);
    expect(frequencyOptions({ min_minutes: 60, max_minutes: 10080 })[0]).toBe(60);
  });
  it("describes daily and interval schedules", () => {
    expect(scheduleText({ daily: true, every_minutes: 60, config: { time: "07:30" } })).toBe("daily at 07:30");
    expect(scheduleText({ daily: false, every_minutes: 120, config: {} })).toBe("every 2 h");
    expect(deliveryText({ delivery: "feed" })).toBe("keeps results on this page");
  });
});

describe("website address check", () => {
  it("accepts public http(s) pages", () => {
    expect(websiteProblem("https://example.org/results")).toBeNull();
    expect(websiteProblem("http://example.org")).toBeNull();
  });
  it("refuses other schemes, embedded credentials and junk", () => {
    expect(websiteProblem("")).toMatch(/Enter/);
    expect(websiteProblem("ftp://example.org")).toMatch(/http/);
    expect(websiteProblem("https://user:pass@example.org")).toMatch(/password/);
    expect(websiteProblem("not a url")).toMatch(/not a web address/);
  });
});
