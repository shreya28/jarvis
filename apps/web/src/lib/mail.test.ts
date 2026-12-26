import { describe, expect, it } from "vitest";
import { citationParts, connectOutcome, dueLabel, sendBlocker } from "@/lib/mail";

describe("mail helpers", () => {
  it("explains every Google redirect outcome", () => {
    expect(connectOutcome(null)).toBeNull();
    expect(connectOutcome("connected")?.tone).toBe("success");
    for (const code of ["denied", "scopes", "no-refresh", "expired", "failed", "weird"]) {
      expect(connectOutcome(code)?.tone).toBe("warning");
    }
    expect(connectOutcome("scopes")?.text).toMatch(/both ticked/);
  });

  it("labels deadlines without guessing", () => {
    expect(dueLabel(null)).toBeNull();
    expect(dueLabel(0)).toBe("Due today");
    expect(dueLabel(1)).toBe("Due tomorrow");
    expect(dueLabel(5)).toBe("Due in 5 days");
    expect(dueLabel(-1)).toBe("Deadline passed");
  });

  it("blocks sending what the API would refuse", () => {
    const ok = { status: "draft" as const, to: ["a@example.com"], body: "Hello", has_placeholders: false };
    expect(sendBlocker(ok)).toBeNull();
    expect(sendBlocker({ ...ok, has_placeholders: true })).toMatch(/CONFIRM/);
    expect(sendBlocker({ ...ok, to: [] })).toMatch(/recipient/);
    expect(sendBlocker({ ...ok, status: "sent" })).toMatch(/already/);
    expect(sendBlocker({ ...ok, body: "  " })).toMatch(/empty/);
  });

  it("splits citations", () => {
    expect(citationParts("Submit the report [1]. Also [2]")).toEqual(["Submit the report ", 1, ". Also ", 2]);
    expect(citationParts("No citations")).toEqual(["No citations"]);
  });
});
