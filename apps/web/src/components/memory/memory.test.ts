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
