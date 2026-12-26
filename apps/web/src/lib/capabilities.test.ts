import { describe, expect, it } from "vitest";
import { CAPABILITIES, INTEGRATIONS } from "@/lib/capabilities";

describe("capability registry", () => {
  it("never marks a phase live before its checkpoint (currently Phase 10)", () => {
    const live = CAPABILITIES.filter((c) => c.status === "live").map((c) => c.phase);
    expect(Math.max(...live)).toBeLessThanOrEqual(10);
  });
  it("flags integrations without an authorised API as blocked", () => {
    const blocked = INTEGRATIONS.filter((i) => i.status === "blocked").map((i) => i.id);
    expect(blocked).toEqual(expect.arrayContaining(["linkedin", "swiggy"]));
  });
});
