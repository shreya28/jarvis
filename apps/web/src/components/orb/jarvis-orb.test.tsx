import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { JarvisOrb, ORB_LABELS, ORB_STATES } from "@/components/orb/jarvis-orb";

describe("JarvisOrb", () => {
  it("defines exactly the seven required states", () => {
    expect(ORB_STATES).toEqual(["idle", "listening", "processing", "speaking", "executing", "completed", "error"]);
  });

  it.each(ORB_STATES)("announces the %s state to assistive technology", (state) => {
    render(<JarvisOrb state={state} size={100} />);
    const orb = screen.getByRole("img", { name: `JARVIS status: ${ORB_LABELS[state]}` });
    expect(orb).toHaveAttribute("data-state", state);
  });

  it("accepts a custom label", () => {
    render(<JarvisOrb state="idle" label="Preview" />);
    expect(screen.getByRole("img", { name: "Preview" })).toBeInTheDocument();
  });
});
