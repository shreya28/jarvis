import { describe, expect, it } from "vitest";
import { CAPABILITIES, INTEGRATIONS } from "@/lib/capabilities";

describe("capability registry", () => {
  it("never marks a phase live before its checkpoint (currently Phase 16)", () => {
    const live = CAPABILITIES.filter((c) => c.status === "live").map((c) => c.phase);
    expect(Math.max(...live)).toBeLessThanOrEqual(16);
  });
  it("lists Google Calendar as ready until the owner consents, and research as live", () => {
    expect(CAPABILITIES.find((c) => c.name === "Google Calendar")?.status).toBe("ready");
    expect(INTEGRATIONS.find((i) => i.id === "calendar")).toMatchObject({ status: "built", href: "/productivity" });
    expect(CAPABILITIES.find((c) => c.name === "Research & documents")?.status).toBe("live");
  });
  it("keeps integrations that need the owner's credentials out of live (Gmail until connected)", () => {
    expect(CAPABILITIES.find((c) => c.name === "Gmail")?.status).toBe("ready");
    expect(INTEGRATIONS.find((i) => i.id === "gmail")).toMatchObject({ status: "built", href: "/mail" });
    expect(CAPABILITIES.find((c) => c.name === "GitHub")?.status).toBe("ready");
    expect(INTEGRATIONS.find((i) => i.id === "github")).toMatchObject({ status: "built", href: "/github" });
  });
  it("flags integrations without an authorised API as blocked", () => {
    const blocked = INTEGRATIONS.filter((i) => i.status === "blocked").map((i) => i.id);
    expect(blocked).toEqual(expect.arrayContaining(["linkedin", "blinkit", "googlepay", "account-aggregator"]));
    expect(blocked).not.toContain("swiggy");
  });
  it("lists finance as statement import only, never a bank connection", () => {
    expect(INTEGRATIONS.find((i) => i.id === "statements")).toMatchObject({ status: "built", href: "/finance" });
    expect(CAPABILITIES.find((c) => c.name === "Finance")?.status).toBe("live");
  });
  it("lists Career as live from public job boards, with the LinkedIn API blocked", () => {
    expect(CAPABILITIES.find((c) => c.name === "Career")?.status).toBe("live");
    expect(INTEGRATIONS.find((i) => i.id === "job-boards")).toMatchObject({ status: "built", href: "/career" });
    expect(INTEGRATIONS.find((i) => i.id === "linkedin")?.status).toBe("blocked");
  });
  it("lists Swiggy as built but ready only after the owner signs in, and Blinkit as blocked", () => {
    expect(INTEGRATIONS.find((i) => i.id === "swiggy")).toMatchObject({ status: "built", href: "/shopping" });
    expect(CAPABILITIES.find((c) => c.name === "Shopping (Swiggy)")?.status).toBe("ready");
  });
});
