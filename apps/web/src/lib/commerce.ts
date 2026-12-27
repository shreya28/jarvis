import { api } from "@/lib/api";
import type { BadgeTone } from "@/components/ui";

/**
 * Shopping (Phase 14, ADR 0015): Swiggy Instamart and Swiggy Food through Swiggy's official MCP servers.
 * Amounts are paise. A field Swiggy did not give is null and is shown as "not given", never estimated.
 */

export type Store = "instamart" | "food";
export type ProviderInfo = { key: string; name: string; kind: string; available: boolean; why: string | null };
export type Status = {
  connected: boolean;
  needs_reconnect: boolean;
  connected_at: string | null;
  address_label: string | null;
  address_selected: boolean;
  last_error: string | null;
  redirect_uri: string;
  providers: ProviderInfo[];
  no_cancel: string;
  live_note: string;
};
export type Address = { id: string; label: string; text: string };
export type UnitPrice = { paise: number; per: string; unit: string };
export type Product = {
  provider: string;
  name: string | null;
  brand: string | null;
  price: number | null;
  mrp: number | null;
  discount_percent: number | null;
  quantity: string | null;
  unit_price: UnitPrice | null;
  rating: number | null;
  reviews: number | null;
  available: boolean | null;
  count: number | null;
  ids: Record<string, string | number>;
  fetched_at: string | null;
};
export type ComparisonPick = { name: string; quantity: string | null; why: string };
export type Comparison = {
  picks: Partial<Record<"lowest_price" | "best_value" | "best_rated" | "biggest_discount", ComparisonPick>>;
  not_given: string[];
  note: string;
};
export type SearchResult = {
  store: Store;
  store_name: string;
  query: string;
  results: Product[];
  comparison: Comparison;
  fetched_at: string;
  untrusted: string;
  empty_note: string | null;
};
export type Cart = {
  store: Store;
  store_name: string;
  items: Product[];
  total: number | null;
  fingerprint: string;
  address_label: string | null;
  fetched_at: string;
  no_cancel: string;
  skipped?: string[];
};
export type Order = {
  id: string;
  store: Store;
  order_id: string | null;
  status: string;
  total: number | null;
  items: { name: string | null; quantity: string | null; count?: number | null; price: number | null }[];
  placed_by: string;
  placed_at: string | null;
  address_label: string | null;
};
export type Placed = { order: Order; pending_payment: boolean; next_step: string };
export type HistoryOrder = { order_id: string; status: string | null; total: number | null; date: string | null; items: string[] };
export type History = { store: Store; orders: HistoryOrder[]; fetched_at: string; note: string };
export type Tracking = { store: Store; order_id: string; status: string | null; eta: string | null; fetched_at: string };
export type ListItem = {
  id: string;
  name: string;
  quantity: number;
  note: string | null;
  done: boolean;
  product: Product | null;
  created_by: string;
};
export type ShoppingList = { id: string; name: string; store: Store; items: ListItem[] };
export type Recommendation = { name: string; times: number; every_days: number; last_days_ago: number; why: string };
export type Recommendations = {
  from_your_history: Recommendation[];
  from_swiggy: Product[];
  swiggy_note: string | null;
  note: string;
};

export const CONFIRM_PHRASE = "PLACE ORDER";
export const ERASE_PHRASE = "DELETE";
export const NOT_GIVEN = "not given";
export const STORE_NAME: Record<Store, string> = { instamart: "Swiggy Instamart", food: "Swiggy Food" };

const INR = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const INR_WHOLE = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

/** ₹ from paise; "not given" when Swiggy did not give a price. */
export function price(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return NOT_GIVEN;
  return (paise % 100 === 0 ? INR_WHOLE : INR).format(paise / 100);
}

export function unitPrice(u: UnitPrice | null): string {
  return u ? `${price(u.paise)} ${u.per}` : NOT_GIVEN;
}

export function rating(p: Pick<Product, "rating" | "reviews">): string {
  if (p.rating === null) return NOT_GIVEN;
  const reviews = p.reviews === null ? "review count not given" : `${p.reviews.toLocaleString("en-IN")} reviews`;
  return `${p.rating.toFixed(1)} ★ (${reviews})`;
}

export function availability(a: boolean | null): { label: string; tone: BadgeTone } {
  if (a === null) return { label: "availability not given", tone: "neutral" };
  return a ? { label: "in stock", tone: "success" } : { label: "out of stock", tone: "danger" };
}

const PICK_LABEL: Record<keyof Comparison["picks"], string> = {
  best_value: "Best value",
  lowest_price: "Lowest price",
  best_rated: "Best rated",
  biggest_discount: "Biggest discount",
};

export function picks(c: Comparison): { key: string; label: string; pick: ComparisonPick }[] {
  return (Object.keys(PICK_LABEL) as (keyof Comparison["picks"])[])
    .filter((k) => c.picks[k])
    .map((k) => ({ key: k, label: PICK_LABEL[k], pick: c.picks[k] as ComparisonPick }));
}

/** The product fields a list keeps: price and pack size as seen, never live-only fields like rating. */
export function snapshot(p: Product) {
  return {
    provider: p.provider,
    name: p.name ?? "",
    brand: p.brand,
    price: p.price,
    mrp: p.mrp,
    quantity: p.quantity,
    unit_price: p.unit_price,
    ids: p.ids,
    fetched_at: p.fetched_at,
  };
}

export function orderTone(status: string | null): BadgeTone {
  const s = (status ?? "").toLowerCase();
  if (/deliver|placed|confirm|success/.test(s)) return "success";
  if (/pending|payment/.test(s)) return "warning";
  if (/cancel|fail/.test(s)) return "danger";
  return "neutral";
}

// ------------------------------------------------------------------------------------------ client

const C = "/api/v1/commerce";
const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });
const q = (params: Record<string, string>) => `?${new URLSearchParams(params).toString()}`;

export const commerce = {
  status: () => api<Status>(`${C}/status`),
  startConnect: () => api<{ url: string }>(`${C}/oauth/start`, { method: "POST" }),
  disconnect: () => api<{ disconnected: boolean; signed_out_at_swiggy: boolean }>(`${C}/account`, { method: "DELETE" }),
  addresses: () => api<{ items: Address[] }>(`${C}/addresses`),
  selectAddress: (address_id: string) =>
    api<{ address_label: string }>(`${C}/address`, { method: "PUT", ...json({ address_id }) }),
  search: (store: Store, query: string) => api<SearchResult>(`${C}/search${q({ store, q: query })}`),
  cart: (store: Store) => api<Cart>(`${C}/cart${q({ store })}`),
  prepareCart: (store: Store, items: { name: string; ids: Product["ids"]; quantity: number }[]) =>
    api<Cart>(`${C}/cart${q({ store })}`, { method: "PUT", ...json({ items }) }),
  clearCart: (store: Store) => api<Cart>(`${C}/cart${q({ store })}`, { method: "DELETE" }),
  checkout: (store: Store, fingerprint: string) =>
    api<Placed>(`${C}/checkout${q({ store })}`, { method: "POST", ...json({ fingerprint, confirm: CONFIRM_PHRASE }) }),
  checkPayment: (ref: string) =>
    api<{ order: Order; paid: boolean; status: string | null }>(`${C}/orders/${encodeURIComponent(ref)}/payment`, {
      method: "POST",
    }),
  orders: () => api<{ items: Order[] }>(`${C}/orders`),
  history: (store: Store) => api<History>(`${C}/history${q({ store })}`),
  track: (store: Store, order_id: string) => api<Tracking>(`${C}/track${q({ store, order_id })}`),
  lists: () => api<{ items: ShoppingList[] }>(`${C}/lists`),
  createList: (name: string, store: Store) =>
    api<ShoppingList>(`${C}/lists`, { method: "POST", ...json({ name, store }) }),
  deleteList: (id: string) => api<void>(`${C}/lists/${id}`, { method: "DELETE" }),
  addItem: (listId: string, body: { name: string; quantity?: number; product?: ReturnType<typeof snapshot> }) =>
    api<{ list: string; item: ListItem }>(`${C}/lists/${encodeURIComponent(listId)}/items`, {
      method: "POST",
      ...json(body),
    }),
  updateItem: (id: string, body: { done?: boolean; quantity?: number; note?: string | null }) =>
    api<ListItem>(`${C}/items/${id}`, { method: "PATCH", ...json(body) }),
  deleteItem: (id: string) => api<void>(`${C}/items/${id}`, { method: "DELETE" }),
  listToCart: (id: string) => api<Cart>(`${C}/lists/${id}/cart`, { method: "POST" }),
  recommendations: () => api<Recommendations>(`${C}/recommendations`),
  erase: () =>
    api<{ deleted: Record<string, number> }>(`${C}/erase`, { method: "POST", ...json({ confirm: ERASE_PHRASE }) }),
};

/** The outcome of Swiggy's sign-in redirect (?swiggy=…). */
export function connectOutcome(code: string | null): { tone: "success" | "warning"; text: string } | null {
  switch (code) {
    case null:
    case "":
      return null;
    case "connected":
      return { tone: "success", text: "Swiggy is connected. Choose a delivery address to start." };
    case "denied":
      return { tone: "warning", text: "You cancelled on Swiggy's screen, so nothing was connected." };
    case "expired":
      return { tone: "warning", text: "That sign-in link had expired or was already used. Connect again." };
    default:
      return { tone: "warning", text: "Swiggy did not finish connecting. Try again in a minute." };
  }
}
