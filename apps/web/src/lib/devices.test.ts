import { describe, expect, it } from "vitest";
import { formatCountdown, secondsLeft } from "@/lib/devices";

describe("pairing countdown", () => {
  it("counts whole seconds and stops at zero", () => {
    const now = Date.parse("2026-12-28T10:00:00Z");
    expect(secondsLeft("2026-12-28T10:10:00Z", now)).toBe(600);
    expect(secondsLeft("2026-12-28T10:00:00.900Z", now)).toBe(0);
    expect(secondsLeft("2026-12-28T09:59:00Z", now)).toBe(0);
  });
  it("formats minutes and seconds", () => {
    expect(formatCountdown(600)).toBe("10:00");
    expect(formatCountdown(65)).toBe("1:05");
    expect(formatCountdown(0)).toBe("0:00");
  });
});
