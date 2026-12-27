"use client";

import { useCallback, useEffect, useId, useState } from "react";
import { ListChecks, PackageSearch, ShoppingBasket, ShoppingCart, Trash2, Truck } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, EmptyState, PageHeader, Panel, Segmented, Skeleton } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  CONFIRM_PHRASE,
  ERASE_PHRASE,
  NOT_GIVEN,
  STORE_NAME,
  availability,
  commerce,
  connectOutcome,
  orderTone,
  picks,
  price,
  rating,
  snapshot,
  unitPrice,
  type Cart,
  type Placed,
  type Product,
  type SearchResult,
  type Status,
  type Store,
} from "@/lib/commerce";
import { useAsync } from "@/lib/use-async";
import { cn } from "@/lib/cn";

const INPUT =
  "h-10 w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3.5 text-[15px] text-ink placeholder:text-muted focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";
const LABEL = "text-[13px] font-medium text-ink-2";

type Tab = "search" | "lists" | "cart" | "orders" | "suggestions";
const TABS: { value: Tab; label: string }[] = [
  { value: "search", label: "Search" },
  { value: "lists", label: "Lists" },
  { value: "cart", label: "Cart" },
  { value: "orders", label: "Orders" },
  { value: "suggestions", label: "For you" },
];
const STORES: { value: Store; label: string }[] = [
  { value: "instamart", label: "Instamart" },
  { value: "food", label: "Food" },
];

function useAction() {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const run = useCallback(async <T,>(key: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(key);
    setError(null);
    try {
      return await fn();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err
          : new ApiError({ type: "about:blank", title: "Error", status: 0, detail: "Something went wrong." }),
      );
      return undefined;
    } finally {
      setBusy(null);
    }
  }, []);
  return { busy, error, run };
}

function Failure({ error }: { error: ApiError | null }) {
  if (!error) return null;
  return (
    <div className="mt-3">
      <Alert requestId={error.requestId}>{error.message}</Alert>
    </div>
  );
}

function Missing({ children }: { children: string }) {
  return children === NOT_GIVEN || children.includes("not given") ? (
    <span className="text-muted italic">{children}</span>
  ) : (
    <>{children}</>
  );
}

function Fetched({ at }: { at: string }) {
  return <p className="text-[12px] text-muted">From Swiggy at {new Date(at).toLocaleTimeString("en-IN")}</p>;
}

// ------------------------------------------------------------------------------------------ connect

function ConnectCard({ st, reload }: { st: Status; reload: () => void }) {
  const { busy, error, run } = useAction();
  const addresses = useAsync(() => (st.connected ? commerce.addresses() : Promise.resolve({ items: [] })), [st.connected]);
  const [confirmOff, setConfirmOff] = useState(false);
  const selectId = useId();

  if (!st.connected) {
    return (
      <Panel>
        <h2 className="font-display text-lg text-ink">{st.needs_reconnect ? "Connect Swiggy again" : "Connect Swiggy"}</h2>
        <p className="mt-2 max-w-2xl text-sm text-ink-2">
          JARVIS uses Swiggy&apos;s official MCP servers. You sign in on Swiggy&apos;s own page; JARVIS never sees your phone
          number or OTP and keeps only a sealed access token. {st.live_note}
        </p>
        {st.last_error && <p className="mt-2 text-sm text-warning">{st.last_error}</p>}
        <div className="mt-4">
          <Button
            loading={busy === "connect"}
            onClick={() => void run("connect", async () => window.location.assign((await commerce.startConnect()).url))}
          >
            Sign in with Swiggy
          </Button>
        </div>
        <Failure error={error} />
      </Panel>
    );
  }

  return (
    <Panel>
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex min-w-60 flex-col gap-1.5">
          <label htmlFor={selectId} className={LABEL}>
            Deliver to
          </label>
          {addresses.status === "ready" ? (
            <select
              id={selectId}
              className={INPUT}
              value={addresses.data.items.find((a) => a.label === st.address_label)?.id ?? ""}
              onChange={(e) =>
                void run("address", async () => {
                  await commerce.selectAddress(e.target.value);
                  reload();
                })
              }
            >
              <option value="" disabled>
                Choose a saved Swiggy address
              </option>
              {addresses.data.items.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label}
                  {a.text && a.text !== a.label ? ` — ${a.text}` : ""}
                </option>
              ))}
            </select>
          ) : addresses.status === "error" ? (
            <Alert requestId={addresses.error.requestId}>{addresses.error.message}</Alert>
          ) : (
            <Skeleton className="h-10" />
          )}
        </div>
        <Badge tone="success">Swiggy connected</Badge>
        <Button variant="ghost" onClick={() => setConfirmOff(true)}>
          Disconnect
        </Button>
      </div>
      <p className="mt-3 text-[12px] text-muted">
        JARVIS stores only the address&apos;s Swiggy id and label. Addresses are managed in the Swiggy app.
      </p>
      <Failure error={error} />
      {confirmOff && (
        <ConfirmDialog
          title="Disconnect Swiggy?"
          confirmLabel="Disconnect"
          busy={busy === "off"}
          onCancel={() => setConfirmOff(false)}
          onConfirm={() =>
            void run("off", async () => {
              await commerce.disconnect();
              setConfirmOff(false);
              reload();
            })
          }
        >
          JARVIS signs out of Swiggy and deletes its token. Your shopping lists stay.
        </ConfirmDialog>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------- search

function ProductRow({ p, onAdd, busy }: { p: Product; onAdd: (p: Product) => void; busy: boolean }) {
  const a = availability(p.available);
  return (
    <tr className="border-t border-border align-top">
      <td className="py-2.5 pr-3">
        <p className="font-medium text-ink">{p.name ?? NOT_GIVEN}</p>
        {p.brand && <p className="text-[12px] text-muted">{p.brand}</p>}
      </td>
      <td className="py-2.5 pr-3">
        <Missing>{p.quantity ?? NOT_GIVEN}</Missing>
      </td>
      <td className="py-2.5 pr-3 whitespace-nowrap">
        <Missing>{price(p.price)}</Missing>
        {p.mrp !== null && p.price !== null && p.mrp > p.price && (
          <span className="ml-1.5 text-[12px] text-muted line-through">{price(p.mrp)}</span>
        )}
        {p.discount_percent ? <Badge tone="accent" className="ml-1.5">{p.discount_percent}% off</Badge> : null}
      </td>
      <td className="py-2.5 pr-3 whitespace-nowrap">
        <Missing>{unitPrice(p.unit_price)}</Missing>
      </td>
      <td className="py-2.5 pr-3 whitespace-nowrap">
        <Missing>{rating(p)}</Missing>
      </td>
      <td className="py-2.5 pr-3">
        <Badge tone={a.tone}>{a.label}</Badge>
      </td>
      <td className="py-2.5 text-right">
        <Button variant="ghost" className="h-8 px-2.5 text-[13px]" disabled={busy} onClick={() => onAdd(p)}>
          Add to list
        </Button>
      </td>
    </tr>
  );
}

function SearchTab({ store, setStore, ready }: { store: Store; setStore: (s: Store) => void; ready: boolean }) {
  const { busy, error, run } = useAction();
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<SearchResult | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const id = useId();

  const search = () =>
    void run("search", async () => {
      setAdded(null);
      setResult(await commerce.search(store, query));
    });
  const add = (p: Product) =>
    void run("add", async () => {
      const r = await commerce.addItem(store === "food" ? "Food" : "Groceries", {
        name: p.name ?? "item",
        product: snapshot(p),
      });
      setAdded(`Added ${r.item.name} to ${r.list}.`);
    });

  return (
    <Panel>
      <div className="flex flex-wrap items-end gap-3">
        <Segmented label="Store" value={store} onChange={setStore} options={STORES} />
        <form
          className="flex min-w-64 flex-1 items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            search();
          }}
        >
          <div className="flex flex-1 flex-col gap-1.5">
            <label htmlFor={id} className={LABEL}>
              Search {STORE_NAME[store]}
            </label>
            <input id={id} className={INPUT} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="milk, atta, dosa…" />
          </div>
          <Button type="submit" loading={busy === "search"} disabled={!ready || query.trim().length < 2}>
            Search
          </Button>
        </form>
      </div>
      {!ready && <p className="mt-3 text-sm text-muted">Connect Swiggy and choose an address to search live.</p>}
      <Failure error={error} />
      {added && (
        <p role="status" className="mt-3 text-sm text-success">
          {added}
        </p>
      )}
      {result && (
        <div className="mt-5">
          {result.results.length === 0 ? (
            <EmptyState icon={<PackageSearch className="size-6" aria-hidden />} title="Nothing to compare">
              {result.empty_note}
            </EmptyState>
          ) : (
            <>
              <h2 className="font-display text-base text-ink">Comparison</h2>
              <ul className="mt-2 grid gap-2 sm:grid-cols-2">
                {picks(result.comparison).map(({ key, label, pick }) => (
                  <li key={key} className="rounded-[var(--radius-md)] border border-border bg-bg-elevated p-3">
                    <p className="text-[12px] font-medium tracking-wide text-accent uppercase">{label}</p>
                    <p className="mt-1 text-sm text-ink">
                      {pick.name}
                      {pick.quantity ? ` · ${pick.quantity}` : ""}
                    </p>
                    <p className="text-[12px] text-muted">{pick.why}</p>
                  </li>
                ))}
              </ul>
              {result.comparison.not_given.length > 0 && (
                <p className="mt-2 text-[12px] text-muted">
                  Swiggy did not give {result.comparison.not_given.join(", ")} for some products; those are shown as
                  &ldquo;not given&rdquo;, never estimated.
                </p>
              )}
              <div className="mt-4 overflow-x-auto">
                <table className="w-full min-w-[760px] text-left text-sm">
                  <caption className="sr-only">Products from {result.store_name}</caption>
                  <thead className="text-[12px] text-muted">
                    <tr>
                      <th className="pb-2 font-medium">Product</th>
                      <th className="pb-2 font-medium">Pack</th>
                      <th className="pb-2 font-medium">Price</th>
                      <th className="pb-2 font-medium">Unit price</th>
                      <th className="pb-2 font-medium">Rating</th>
                      <th className="pb-2 font-medium">Availability</th>
                      <th className="pb-2" />
                    </tr>
                  </thead>
                  <tbody>
                    {result.results.map((p, i) => (
                      <ProductRow key={`${p.name}-${p.quantity}-${i}`} p={p} onAdd={add} busy={busy === "add"} />
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="mt-3 flex flex-col gap-1">
                <Fetched at={result.fetched_at} />
                <p className="text-[12px] text-muted">{result.untrusted}</p>
              </div>
            </>
          )}
        </div>
      )}
    </Panel>
  );
}

// -------------------------------------------------------------------------------------------- lists

function ListsTab({ ready, onCart }: { ready: boolean; onCart: (c: Cart) => void }) {
  const lists = useAsync(() => commerce.lists(), []);
  const { busy, error, run } = useAction();
  const [name, setName] = useState("");
  const [skipped, setSkipped] = useState<string[]>([]);
  const nameId = useId();

  if (lists.status === "loading") return <Skeleton className="h-40" />;
  if (lists.status === "error") return <Alert requestId={lists.error.requestId}>{lists.error.message}</Alert>;
  const items = lists.data.items;

  return (
    <div className="flex flex-col gap-4">
      <Panel>
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void run("new", async () => {
              await commerce.createList(name, "instamart");
              setName("");
              await lists.reload();
            });
          }}
        >
          <div className="flex min-w-60 flex-col gap-1.5">
            <label htmlFor={nameId} className={LABEL}>
              New list
            </label>
            <input id={nameId} className={INPUT} value={name} onChange={(e) => setName(e.target.value)} placeholder="Weekly groceries" />
          </div>
          <Button type="submit" variant="ghost" disabled={!name.trim()} loading={busy === "new"}>
            Create list
          </Button>
        </form>
        <p className="mt-2 text-[12px] text-muted">Use &ldquo;Add to list&rdquo; on a search result to pick an exact product.</p>
        <Failure error={error} />
        {skipped.length > 0 && (
          <p role="status" className="mt-2 text-sm text-warning">
            Not added to the cart (no product picked yet): {skipped.join(", ")}
          </p>
        )}
      </Panel>
      {items.length === 0 ? (
        <EmptyState icon={<ListChecks className="size-6" aria-hidden />} title="No shopping lists yet" />
      ) : (
        items.map((l) => (
          <Panel key={l.id}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-display text-lg text-ink">
                {l.name} <span className="text-sm text-muted">· {STORE_NAME[l.store]}</span>
              </h2>
              <div className="flex gap-2">
                <Button
                  variant="ghost"
                  disabled={!ready || !l.items.some((i) => i.product && !i.done)}
                  loading={busy === `cart-${l.id}`}
                  onClick={() =>
                    void run(`cart-${l.id}`, async () => {
                      const c = await commerce.listToCart(l.id);
                      setSkipped(c.skipped ?? []);
                      onCart(c);
                    })
                  }
                >
                  Put in cart
                </Button>
                <Button
                  variant="ghost"
                  aria-label={`Delete list ${l.name}`}
                  onClick={() =>
                    void run(`del-${l.id}`, async () => {
                      await commerce.deleteList(l.id);
                      await lists.reload();
                    })
                  }
                >
                  Delete
                </Button>
              </div>
            </div>
            {l.items.length === 0 ? (
              <p className="mt-2 text-sm text-muted">Empty.</p>
            ) : (
              <ul className="mt-3 divide-y divide-border">
                {l.items.map((i) => (
                  <li key={i.id} className="flex flex-wrap items-center gap-3 py-2">
                    <input
                      type="checkbox"
                      className="size-4 accent-[var(--color-accent)]"
                      checked={i.done}
                      aria-label={`Bought ${i.name}`}
                      onChange={(e) =>
                        void run(`done-${i.id}`, async () => {
                          await commerce.updateItem(i.id, { done: e.target.checked });
                          await lists.reload();
                        })
                      }
                    />
                    <span className={cn("flex-1 text-sm text-ink", i.done && "text-muted line-through")}>
                      {i.quantity} x {i.name}
                      {i.product ? (
                        <span className="ml-2 text-[12px] text-muted">
                          {i.product.quantity ?? ""} · {price(i.product.price)} when added
                        </span>
                      ) : (
                        <span className="ml-2 text-[12px] text-muted">no product picked</span>
                      )}
                    </span>
                    <Button
                      variant="ghost"
                      className="h-8 px-2 text-[13px]"
                      aria-label={`Remove ${i.name}`}
                      onClick={() =>
                        void run(`rm-${i.id}`, async () => {
                          await commerce.deleteItem(i.id);
                          await lists.reload();
                        })
                      }
                    >
                      Remove
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        ))
      )}
    </div>
  );
}

// --------------------------------------------------------------------------------------------- cart

function CartTab({ store, setStore, ready, latest }: { store: Store; setStore: (s: Store) => void; ready: boolean; latest: Cart | null }) {
  const cart = useAsync(() => (ready ? commerce.cart(store) : Promise.resolve(null)), [store, ready, latest]);
  const { busy, error, run } = useAction();
  const [confirming, setConfirming] = useState(false);
  const [typed, setTyped] = useState("");
  const [placed, setPlaced] = useState<Placed | null>(null);
  const typedId = useId();

  return (
    <Panel>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmented label="Cart store" value={store} onChange={setStore} options={STORES} />
        {cart.status === "ready" && cart.data && cart.data.items.length > 0 && (
          <Button
            variant="ghost"
            loading={busy === "clear"}
            onClick={() =>
              void run("clear", async () => {
                await commerce.clearCart(store);
                await cart.reload();
              })
            }
          >
            Empty cart
          </Button>
        )}
      </div>
      {!ready ? (
        <p className="mt-4 text-sm text-muted">Connect Swiggy and choose an address to see your cart.</p>
      ) : cart.status === "loading" ? (
        <Skeleton className="mt-4 h-32" />
      ) : cart.status === "error" ? (
        <div className="mt-4">
          <Alert requestId={cart.error.requestId}>{cart.error.message}</Alert>
        </div>
      ) : cart.data && cart.data.items.length > 0 ? (
        <div className="mt-4">
          <ul className="divide-y divide-border">
            {cart.data.items.map((i, n) => (
              <li key={`${i.name}-${n}`} className="flex justify-between gap-3 py-2 text-sm">
                <span className="text-ink">
                  {i.count ? `${i.count} x ` : ""}
                  {i.name} <span className="text-muted">{i.quantity ?? ""}</span>
                </span>
                <Missing>{price(i.price)}</Missing>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-base text-ink">
            Total to pay: <strong>{price(cart.data.total)}</strong>
            {cart.data.address_label && <span className="text-sm text-muted"> · to {cart.data.address_label}</span>}
          </p>
          <Fetched at={cart.data.fetched_at} />
          <p className="mt-2 text-sm text-warning">{cart.data.no_cancel}</p>
          <div className="mt-4">
            <Button onClick={() => setConfirming(true)}>Place order…</Button>
          </div>
        </div>
      ) : (
        <div className="mt-4">
          <EmptyState icon={<ShoppingCart className="size-6" aria-hidden />} title="Your cart is empty">
            Put a list in the cart, or ask the Commerce agent to prepare one.
          </EmptyState>
        </div>
      )}
      <Failure error={error} />
      {placed && (
        <div role="status" className="mt-4 rounded-[var(--radius-md)] border border-success/40 bg-success/10 p-3 text-sm text-ink">
          Order {placed.order.order_id ?? ""} placed for {price(placed.order.total)}. {placed.next_step}
        </div>
      )}
      {confirming && cart.status === "ready" && cart.data && (
        <ConfirmDialog
          title={`Place this ${STORE_NAME[store]} order?`}
          confirmLabel="Place order"
          busy={busy === "order"}
          confirmDisabled={typed !== CONFIRM_PHRASE}
          onCancel={() => {
            setConfirming(false);
            setTyped("");
          }}
          onConfirm={() =>
            void run("order", async () => {
              const fp = (cart.data as Cart).fingerprint;
              setPlaced(await commerce.checkout(store, fp));
              setConfirming(false);
              setTyped("");
              await cart.reload();
            })
          }
        >
          <p>
            {price(cart.data.total)} to {cart.data.address_label ?? "your chosen address"}. {cart.data.no_cancel} If the
            cart changes before you confirm, JARVIS stops and shows it again.
          </p>
          <label htmlFor={typedId} className={cn(LABEL, "mt-3 block")}>
            Type {CONFIRM_PHRASE} to confirm
          </label>
          <input id={typedId} className={cn(INPUT, "mt-1.5")} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
        </ConfirmDialog>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------- orders

function OrdersTab({ store, setStore, ready }: { store: Store; setStore: (s: Store) => void; ready: boolean }) {
  const mine = useAsync(() => commerce.orders(), []);
  const history = useAsync(() => (ready ? commerce.history(store) : Promise.resolve(null)), [store, ready]);
  const { busy, error, run } = useAction();
  const [tracking, setTracking] = useState<Record<string, string>>({});

  const track = (orderId: string) =>
    void run(`track-${orderId}`, async () => {
      const t = await commerce.track(store, orderId);
      setTracking((m) => ({ ...m, [orderId]: `${t.status ?? "status not given"}${t.eta ? ` · ${t.eta}` : ""}` }));
    });

  return (
    <div className="flex flex-col gap-4">
      <Panel>
        <h2 className="font-display text-lg text-ink">Placed through JARVIS</h2>
        {mine.status === "ready" && mine.data.items.length > 0 ? (
          <ul className="mt-3 divide-y divide-border">
            {mine.data.items.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center gap-3 py-2 text-sm">
                <span className="flex-1 text-ink">
                  {STORE_NAME[o.store]} · {o.order_id ?? "order id not given"} · {price(o.total)}
                  <span className="ml-2 text-[12px] text-muted">by {o.placed_by}</span>
                </span>
                <Badge tone={orderTone(o.status)}>{o.status.replace("_", " ")}</Badge>
                {o.status === "pending_payment" && (
                  <Button
                    variant="ghost"
                    className="h-8 px-2.5 text-[13px]"
                    loading={busy === `pay-${o.id}`}
                    onClick={() =>
                      void run(`pay-${o.id}`, async () => {
                        await commerce.checkPayment(o.id);
                        await mine.reload();
                      })
                    }
                  >
                    Check payment
                  </Button>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-sm text-muted">{mine.status === "loading" ? "Loading…" : "None yet."}</p>
        )}
      </Panel>
      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-display text-lg text-ink">Swiggy order history</h2>
          <Segmented label="History store" value={store} onChange={setStore} options={STORES} />
        </div>
        {!ready ? (
          <p className="mt-3 text-sm text-muted">Connect Swiggy to read your order history.</p>
        ) : history.status === "loading" ? (
          <Skeleton className="mt-3 h-24" />
        ) : history.status === "error" ? (
          <div className="mt-3">
            <Alert requestId={history.error.requestId}>{history.error.message}</Alert>
          </div>
        ) : history.data && history.data.orders.length > 0 ? (
          <>
            <ul className="mt-3 divide-y divide-border">
              {history.data.orders.map((o) => (
                <li key={o.order_id} className="flex flex-wrap items-center gap-3 py-2 text-sm">
                  <span className="flex-1 text-ink">
                    {o.order_id} · {price(o.total)}
                    {o.date && <span className="ml-2 text-[12px] text-muted">{o.date.slice(0, 10)}</span>}
                    {o.items.length > 0 && <span className="block text-[12px] text-muted">{o.items.join(", ")}</span>}
                  </span>
                  <Badge tone={orderTone(o.status)}>{o.status ?? "status not given"}</Badge>
                  <Button variant="ghost" className="h-8 px-2.5 text-[13px]" loading={busy === `track-${o.order_id}`} onClick={() => track(o.order_id)}>
                    <Truck className="size-4" aria-hidden /> Track
                  </Button>
                  {tracking[o.order_id] && (
                    <span role="status" className="w-full text-[12px] text-ink-2">
                      Now: {tracking[o.order_id]}
                    </span>
                  )}
                </li>
              ))}
            </ul>
            <p className="mt-2 text-[12px] text-muted">{history.data.note}</p>
          </>
        ) : (
          <p className="mt-3 text-sm text-muted">Swiggy returned no orders JARVIS could read.</p>
        )}
        <Failure error={error} />
      </Panel>
    </div>
  );
}

// -------------------------------------------------------------------------------------- suggestions

function SuggestionsTab() {
  const rec = useAsync(() => commerce.recommendations(), []);
  if (rec.status === "loading") return <Skeleton className="h-40" />;
  if (rec.status === "error") return <Alert requestId={rec.error.requestId}>{rec.error.message}</Alert>;
  const r = rec.data;
  return (
    <Panel>
      <h2 className="font-display text-lg text-ink">Due again, from your history</h2>
      {r.from_your_history.length === 0 ? (
        <p className="mt-2 text-sm text-muted">Nothing yet: suggestions start after you have bought something a few times.</p>
      ) : (
        <ul className="mt-2 divide-y divide-border">
          {r.from_your_history.map((s) => (
            <li key={s.name} className="py-2 text-sm">
              <span className="text-ink">{s.name}</span>
              <span className="ml-2 text-[12px] text-muted">{s.why}</span>
            </li>
          ))}
        </ul>
      )}
      <h2 className="mt-6 font-display text-lg text-ink">Your go-to items on Instamart</h2>
      {r.from_swiggy.length === 0 ? (
        <p className="mt-2 text-sm text-muted">{r.swiggy_note ?? "Swiggy returned none."}</p>
      ) : (
        <ul className="mt-2 divide-y divide-border">
          {r.from_swiggy.map((p, i) => (
            <li key={`${p.name}-${i}`} className="py-2 text-sm text-ink">
              {p.name} <span className="text-muted">{p.quantity ?? ""}</span> · <Missing>{price(p.price)}</Missing>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-4 text-[12px] text-muted">{r.note}</p>
    </Panel>
  );
}

// --------------------------------------------------------------------------------------------- view

export function ShoppingView() {
  const status = useAsync(() => commerce.status(), []);
  const [banner] = useState(() =>
    typeof window === "undefined" ? null : connectOutcome(new URLSearchParams(window.location.search).get("swiggy")),
  );
  const [tab, setTab] = useState<Tab>("search");
  const [store, setStore] = useState<Store>("instamart");
  const [latestCart, setLatestCart] = useState<Cart | null>(null);
  const [erasing, setErasing] = useState(false);
  const [typed, setTyped] = useState("");
  const { busy, error, run } = useAction();
  const eraseId = useId();

  useEffect(() => {
    if (window.location.search.includes("swiggy=")) window.history.replaceState(null, "", "/shopping");
  }, []);

  if (status.status === "loading") return <Skeleton className="h-96" />;
  if (status.status === "error") return <Alert requestId={status.error.requestId}>{status.error.message}</Alert>;
  const st = status.data;
  const ready = st.connected && st.address_selected;
  const blocked = st.providers.filter((p) => !p.available);

  return (
    <div>
      <PageHeader
        title="Shopping"
        description="Swiggy Instamart and Food through Swiggy's official MCP servers. Live prices only; nothing is ordered without you typing PLACE ORDER."
      />
      {banner && (
        <div role="status" className={cn("mb-4 rounded-[var(--radius-md)] border p-3 text-sm", banner.tone === "success" ? "border-success/40 bg-success/10 text-ink" : "border-warning/40 bg-warning/10 text-ink")}>
          {banner.text}
        </div>
      )}
      <div className="flex flex-col gap-4">
        <ConnectCard st={st} reload={() => void status.reload()} />
        <div className="flex flex-wrap items-center gap-3">
          <Segmented label="Shopping section" value={tab} onChange={setTab} options={TABS} />
        </div>
        {tab === "search" && <SearchTab store={store} setStore={setStore} ready={ready} />}
        {tab === "lists" && (
          <ListsTab
            ready={ready}
            onCart={(c) => {
              setStore(c.store);
              setLatestCart(c);
              setTab("cart");
            }}
          />
        )}
        {tab === "cart" && <CartTab store={store} setStore={setStore} ready={ready} latest={latestCart} />}
        {tab === "orders" && <OrdersTab store={store} setStore={setStore} ready={ready} />}
        {tab === "suggestions" && <SuggestionsTab />}
        {blocked.map((p) => (
          <Panel key={p.key} className="p-4">
            <p className="text-sm text-ink">
              <ShoppingBasket className="mr-1.5 inline size-4 text-muted" aria-hidden />
              {p.name}: <Badge tone="danger">blocked</Badge> <span className="text-ink-2">{p.why}</span>
            </p>
          </Panel>
        ))}
        <Panel className="p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-ink-2">
              <Trash2 className="mr-1.5 inline size-4 text-muted" aria-hidden />
              Delete every shopping list, saved order and your Swiggy connection from JARVIS.
            </p>
            <Button variant="ghost" onClick={() => setErasing(true)}>
              Erase shopping data…
            </Button>
          </div>
          <Failure error={error} />
        </Panel>
      </div>
      {erasing && (
        <ConfirmDialog
          title="Erase all shopping data?"
          confirmLabel="Erase"
          busy={busy === "erase"}
          confirmDisabled={typed !== ERASE_PHRASE}
          onCancel={() => {
            setErasing(false);
            setTyped("");
          }}
          onConfirm={() =>
            void run("erase", async () => {
              await commerce.erase();
              setErasing(false);
              setTyped("");
              await status.reload();
            })
          }
        >
          <p>This cannot be undone. Orders already placed with Swiggy are not affected.</p>
          <label htmlFor={eraseId} className={cn(LABEL, "mt-3 block")}>
            Type {ERASE_PHRASE} to confirm
          </label>
          <input id={eraseId} className={cn(INPUT, "mt-1.5")} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
        </ConfirmDialog>
      )}
    </div>
  );
}
