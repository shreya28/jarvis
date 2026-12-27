import { describe, expect, it } from "vitest";
import { availability, connectOutcome, orderTone, picks, price, rating, snapshot, unitPrice, type Product } from "@/lib/commerce";

const milk: Product = {
  provider: "instamart",
  name: "Sample Toned Milk",
  brand: "Sample",
  price: 5400,
  mrp: 6000,
  discount_percent: 10,
  quantity: "1 L",
  unit_price: { paise: 540, per: "per 100 ml", unit: "ml" },
  rating: 4.4,
  reviews: 2100,
  available: true,
  count: null,
  ids: { spinId: "8800120034568" },
  fetched_at: "2026-12-27T10:00:00+00:00",
};

describe("commerce helpers", () => {
  it("shows rupees from paise and says when Swiggy gave no price", () => {
    expect(price(5400)).toBe("₹54");
    expect(price(12345)).toBe("₹123.45");
    expect(price(12345600)).toBe("₹1,23,456");
    expect(price(null)).toBe("not given");
    expect(unitPrice(milk.unit_price)).toBe("₹5.40 per 100 ml");
    expect(unitPrice(null)).toBe("not given");
  });

  it("never invents a rating, review count or availability", () => {
    expect(rating(milk)).toBe("4.4 ★ (2,100 reviews)");
    expect(rating({ rating: 4.1, reviews: null })).toBe("4.1 ★ (review count not given)");
    expect(rating({ rating: null, reviews: 30 })).toBe("not given");
    expect(availability(null)).toEqual({ label: "availability not given", tone: "neutral" });
    expect(availability(false).label).toBe("out of stock");
  });

  it("orders comparison picks with best value first", () => {
    const out = picks({
      picks: {
        lowest_price: { name: "A", quantity: "500 ml", why: "lowest price" },
        best_value: { name: "B", quantity: "1 L", why: "₹5.40 per 100 ml" },
      },
      not_given: [],
      note: "",
    });
    expect(out.map((p) => p.label)).toEqual(["Best value", "Lowest price"]);
  });

  it("keeps only stable product fields in a list snapshot", () => {
    const s = snapshot(milk);
    expect(s).toMatchObject({ name: "Sample Toned Milk", price: 5400, quantity: "1 L", ids: { spinId: "8800120034568" } });
    expect(s).not.toHaveProperty("rating");
    expect(s).not.toHaveProperty("available");
  });

  it("explains Swiggy's sign-in outcome and order states", () => {
    expect(connectOutcome("connected")?.tone).toBe("success");
    expect(connectOutcome("denied")?.text).toContain("cancelled");
    expect(connectOutcome(null)).toBeNull();
    expect(orderTone("PENDING_PAYMENT")).toBe("warning");
    expect(orderTone("DELIVERED")).toBe("success");
    expect(orderTone(null)).toBe("neutral");
  });
});
