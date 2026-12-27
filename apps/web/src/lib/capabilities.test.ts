import { describe, expect, it } from "vitest";
import { CAPABILITIES, INTEGRATIONS } from "@/lib/capabilities";

describe("capability registry", () => {
  it("never marks a phase live before its checkpoint (currently Phase 12)", () => {
    const live = CAPABILITIES.filter((c) => c.status === "live").map((c) => c.phase);
    expect(Math.max(...live)).toBeLessThanOrEqual(12);
  });
  it("keeps integrations that need the owner's credentials out of live (Gmail until connected)", () => {
    expect(CAPABILITIES.find((c) => c.name === "Gmail")?.status).toBe("ready");
    expect(INTEGRATIONS.find((i) => i.id === "gmail")).toMatchObject({ status: "built", href: "/mail" });
    expect(CAPABILITIES.find((c) => c.name === "GitHub")?.status).toBe("ready");
    expect(INTEGRATIONS.find((i) => i.id === "github")).toMatchObject({ status: "built", href: "/github" });
  });
  it("flags integrations without an authorised API as blocked", () => {
    const blocked = INTEGRATIONS.filter((i) => i.status === "blocked").map((i) => i.id);
    expect(blocked).toEqual(expect.arrayContaining(["linkedin", "swiggy"]));
  });
});
