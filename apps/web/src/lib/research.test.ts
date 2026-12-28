import { describe, expect, it } from "vitest";
import { authorLine, authorship, checkSummary, fileProblem } from "@/lib/research";

describe("research helpers", () => {
  it("labels who wrote a report so interpretation is never mistaken for verified text", () => {
    expect(authorship({ generated_by: "model", model: "ollama:granite", created_by: "owner" })).toMatchObject({
      tone: "accent",
      label: "AI interpretation · ollama:granite",
    });
    expect(authorship({ generated_by: "model", model: "x", created_by: "owner" }).hint).toMatch(/reasoning was not/);
    expect(authorship({ generated_by: "rules", model: null, created_by: "owner" }).label).toBe("Extracted, no model");
    expect(authorship({ generated_by: "owner", model: null, created_by: "owner" }).label).toBe("Written by you");
    expect(authorship({ generated_by: "owner", model: null, created_by: "agent:research" }).label).toBe("Written by an agent");
  });

  it("summarises citation checks", () => {
    expect(checkSummary(null)).toBeNull();
    expect(checkSummary({})).toBeNull();
    expect(checkSummary({ cited: [1, 2], quotes_verified: 1, quotes_not_found: 1, removed_citations: [9] })).toBe(
      "cites 2 source(s) · 1 quote(s) found word for word · 1 quote(s) not found in their source · removed citation(s) to missing source(s): [9]",
    );
  });

  it("lists authors without inventing any", () => {
    expect(authorLine([])).toBe("Authors not given");
    expect(authorLine(["A", "B"])).toBe("A, B");
    expect(authorLine(["A", "B", "C", "D", "E"])).toBe("A, B, C and 2 more");
  });

  it("explains files it cannot read", () => {
    expect(fileProblem({ name: "paper.PDF", size: 1000 })).toBeNull();
    expect(fileProblem({ name: "deck.pptx", size: 1000 })).toBeNull();
    expect(fileProblem({ name: "run.exe", size: 10 })).toMatch(/reads PDF/);
    expect(fileProblem({ name: "big.pdf", size: 21 * 1024 * 1024 })).toMatch(/20 MB/);
    expect(fileProblem({ name: "empty.md", size: 0 })).toMatch(/empty/);
  });
});
