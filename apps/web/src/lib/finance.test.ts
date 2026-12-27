import { describe, expect, it } from "vitest";
import { change, fileProblem, inr, inrShort, rupees, shiftMonth, signed } from "@/lib/finance";

describe("finance helpers", () => {
  it("formats paise as rupees with Indian grouping, lakh and crore", () => {
    expect(inr(12345600)).toBe("₹1,23,456");
    expect(inr(123450)).toBe("₹1,234.50");
    expect(inr(123456, { whole: true })).toBe("₹1,235");
    expect(inrShort(4500000)).toBe("₹45,000");
    expect(inrShort(45000000)).toBe("₹4.5 lakh");
    expect(inrShort(1250000000)).toBe("₹1.25 crore");
    expect(inrShort(-30000000)).toBe("-₹3 lakh");
  });

  it("signs money in and out", () => {
    expect(signed({ amount: 45000, direction: "debit" })).toBe("−₹450");
    expect(signed({ amount: 8500000, direction: "credit" })).toBe("+₹85,000");
  });

  it("moves between months across years", () => {
    expect(shiftMonth("2026-12", 1)).toBe("2027-01");
    expect(shiftMonth("2026-01", -1)).toBe("2025-12");
    expect(shiftMonth("2026-06", -18)).toBe("2024-12");
  });

  it("compares with the month before only when there is one", () => {
    expect(change(150, 100)).toBe(50);
    expect(change(50, 100)).toBe(-50);
    expect(change(100, 0)).toBeNull();
  });

  it("reads typed rupee amounts and checks files before reading them", () => {
    expect(rupees("₹5,000")).toBe(5000);
    expect(rupees(" 249.50 ")).toBe(249.5);
    expect(rupees("0")).toBeNull();
    expect(rupees("abc")).toBeNull();
    expect(fileProblem({ name: "nov.csv", size: 2048 })).toBeNull();
    expect(fileProblem({ name: "nov.PDF", size: 2048 })).toBeNull();
    expect(fileProblem({ name: "nov.xlsx", size: 2048 })).toMatch(/CSV or PDF/);
    expect(fileProblem({ name: "big.csv", size: 6 * 1024 * 1024 })).toMatch(/5 MB/);
    expect(fileProblem({ name: "empty.csv", size: 0 })).toMatch(/empty/);
  });
});
