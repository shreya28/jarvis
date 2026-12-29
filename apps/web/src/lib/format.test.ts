import { describe, expect, it } from "vitest";
import { describeUserAgent, greeting, relativeTime } from "@/lib/format";

describe("relativeTime", () => {
  const now = Date.parse("2026-12-23T12:00:00Z");
  it("says just now for recent events", () => {
    expect(relativeTime("2026-12-23T11:59:40Z", now)).toBe("just now");
  });
  it("uses minutes, hours and days", () => {
    expect(relativeTime("2026-12-23T11:55:00Z", now)).toBe("5 minutes ago");
    expect(relativeTime("2026-12-23T09:00:00Z", now)).toBe("3 hours ago");
    expect(relativeTime("2026-12-22T12:00:00Z", now)).toBe("yesterday");
  });
});

describe("describeUserAgent", () => {
  it("names paired phones by the name they were given", () => {
    expect(describeUserAgent("JARVIS android app · Pixel 8")).toBe("Pixel 8 (JARVIS app on Android)");
    expect(describeUserAgent("JARVIS ios app · My iPhone")).toBe("My iPhone (JARVIS app on iOS)");
  });
  it("names common browsers and systems", () => {
    expect(
      describeUserAgent(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36",
      ),
    ).toBe("Chrome on Windows");
    expect(describeUserAgent("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/140.0 Safari/537.36 Edg/140.0")).toBe(
      "Edge on Windows",
    );
    expect(describeUserAgent(null)).toBe("Unknown device");
  });
});

describe("greeting", () => {
  it("follows the time of day", () => {
    expect(greeting(new Date(2026, 0, 1, 9))).toBe("Good morning");
    expect(greeting(new Date(2026, 0, 1, 14))).toBe("Good afternoon");
    expect(greeting(new Date(2026, 0, 1, 20))).toBe("Good evening");
    expect(greeting(new Date(2026, 0, 1, 2))).toBe("Working late");
  });
});
