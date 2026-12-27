import { describe, expect, it } from "vitest";
import { NOT_GIVEN, deadlineText, given, nextStages, splitList, stipendText, verifiedText, workModeText } from "@/lib/career";

describe("career helpers", () => {
  it("shows stipends exactly as stated and never guesses", () => {
    expect(stipendText({ min: 40000, currency: "INR", period: "month" })).toBe("₹40,000 a month");
    expect(stipendText({ min: 1200000, max: 1800000, currency: "INR", period: "year" })).toBe("₹12,00,000–₹18,00,000 a year");
    expect(stipendText({ min: 2000, currency: "USD", period: null })).toBe("$2,000 (period not given)");
    expect(stipendText({ unpaid: true })).toBe("Unpaid");
    expect(stipendText(null)).toBe(NOT_GIVEN);
  });
  it("labels missing fields as not given", () => {
    expect(workModeText(null)).toBe(NOT_GIVEN);
    expect(workModeText("onsite")).toBe("On-site");
    expect(given("")).toBe(NOT_GIVEN);
    expect(deadlineText(null)).toBe(NOT_GIVEN);
  });
  it("counts down deadlines and marks passed ones", () => {
    const today = new Date("2026-12-27T10:00:00");
    expect(deadlineText("2026-12-30", today)).toContain("3 days left");
    expect(deadlineText("2026-12-01", today)).toContain("passed");
    expect(deadlineText("2027-03-15", today)).not.toContain("left");
  });
  it("lets the owner submit only after approving, and track only after submitting", () => {
    expect(nextStages({ stage: "review", submitted_at: null })).not.toContain("submit");
    expect(nextStages({ stage: "approve", submitted_at: null })).toContain("submit");
    expect(nextStages({ stage: "approve", submitted_at: null })).not.toContain("track");
    expect(nextStages({ stage: "submit", submitted_at: "2026-12-27T10:00:00Z" })).toContain("track");
  });
  it("says how each role was verified", () => {
    expect(verifiedText({ verified: true, how: "Read from Acme's own public Lever job board" })).toMatch(/^Verified/);
    expect(verifiedText({ verified: false, how: "Added by you", note: "Not checked" })).toBe("Not verified: Not checked");
  });
  it("splits lists without duplicates", () => {
    expect(splitList("Python, SQL\npython, , Git")).toEqual(["Python", "SQL", "Git"]);
  });
});
