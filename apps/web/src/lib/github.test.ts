import { describe, expect, it } from "vitest";
import { changeCount, findingPlace, mergeBlocker } from "@/lib/github";

describe("github helpers", () => {
  it("says where a finding points", () => {
    expect(findingPlace({ level: "low", text: "x", file: "src/app.js", line: 12 })).toBe("src/app.js:12");
    expect(findingPlace({ level: "low", text: "x", file: "src/app.js" })).toBe("src/app.js");
    expect(findingPlace({ level: "info", text: "x" })).toBe("overall");
  });

  it("blocks a merge the server refuses, and a protected base until its name is typed", () => {
    expect(mergeBlocker({ merge_blocked: "Checks are failing: test.", state: "open" }, "main", "main", true)).toBe(
      "Checks are failing: test.",
    );
    expect(mergeBlocker({ merge_blocked: null, state: "open" }, "", "main", true)).toBe("Type main to confirm.");
    expect(mergeBlocker({ merge_blocked: null, state: "open" }, "mai", "main", true)).toBe("Type main to confirm.");
    expect(mergeBlocker({ merge_blocked: null, state: "open" }, " main ", "main", true)).toBeNull();
    expect(mergeBlocker({ merge_blocked: null, state: "open" }, "", "dev", false)).toBeNull();
  });

  it("counts project changes since the import", () => {
    expect(changeCount({ added: ["a"], changed: ["b", "c"], deleted: [] })).toBe(3);
  });
});
