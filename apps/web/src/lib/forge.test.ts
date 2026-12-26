import { describe, expect, it } from "vitest";
import { isWorking, roleTitle, statusTone, stepState, WORKFLOW } from "./forge";
import { actorLabel } from "./workspace";

describe("forge workflow", () => {
  it("covers the spec's development loop in order", () => {
    expect(WORKFLOW.map((w) => w.stage)).toEqual([
      "specification",
      "architecture",
      "milestones",
      "plan_review",
      "structure",
      "implement",
      "test",
      "review",
      "fix",
      "docs",
      "checkpoint",
      "security",
    ]);
  });

  it("marks earlier steps done, the current one current and later ones to do", () => {
    const build = { stage: "test", status: "building" as const };
    expect(stepState(build, "architecture")).toBe("done");
    expect(stepState(build, "implement")).toBe("done");
    expect(stepState(build, "test")).toBe("current");
    expect(stepState(build, "review")).toBe("todo");
    expect(stepState(build, "security")).toBe("todo");
  });

  it("shows every step done once the build completed", () => {
    expect(stepState({ stage: "done", status: "completed" }, "security")).toBe("done");
  });

  it("waits on the owner at plan review", () => {
    const build = { stage: "plan_review", status: "awaiting_approval" as const };
    expect(stepState(build, "plan_review")).toBe("current");
    expect(stepState(build, "structure")).toBe("todo");
    expect(statusTone("awaiting_approval")).toBe("warning");
    expect(isWorking("awaiting_approval")).toBe(false);
  });

  it("knows which statuses are still working", () => {
    expect(isWorking("planning")).toBe(true);
    expect(isWorking("building")).toBe(true);
    expect(isWorking("needs_attention")).toBe(false);
    expect(statusTone("needs_attention")).toBe("warning");
    expect(statusTone("completed")).toBe("success");
  });

  it("names Forge roles and actors in plain words", () => {
    expect(roleTitle("reviewer")).toBe("Code Reviewer");
    expect(roleTitle("forge-qa")).toBe("QA Engineer");
    expect(actorLabel("forge-backend")).toBe("Forge Backend Engineer");
    expect(actorLabel("forge")).toBe("JARVIS Forge");
    expect(actorLabel("coding")).toBe("Coding Agent");
  });
});
