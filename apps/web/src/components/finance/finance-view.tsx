"use client";

import { useCallback, useId, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Download, FileUp, IndianRupee, PiggyBank, Repeat, Wallet } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, EmptyState, PageHeader, Panel, Segmented, Skeleton } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  BUDGET_TONE,
  ERASE_PHRASE,
  GOAL_TONE,
  SOURCE_LABEL,
  change,
  dayLabel,
  fileProblem,
  finance,
  inr,
  inrShort,
  monthLabel,
  rupees,
  shiftMonth,
  signed,
  type Cadence,
  type Direction,
  type ImportResult,
  type Overview,
  type Transaction,
} from "@/lib/finance";
import { useAsync } from "@/lib/use-async";
import { cn } from "@/lib/cn";

const AREA =
  "w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3.5 text-[15px] text-ink placeholder:text-muted focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";
const INPUT = `${AREA} h-10`;
const LABEL = "text-[13px] font-medium text-ink-2";

type Tab = "overview" | "transactions" | "import" | "budgets" | "recurring" | "goals" | "payments";
const TABS: { value: Tab; label: string }[] = [
  { value: "overview", label: "Overview" },
  { value: "transactions", label: "Transactions" },
  { value: "import", label: "Import" },
  { value: "budgets", label: "Budgets" },
  { value: "recurring", label: "Recurring" },
  { value: "goals", label: "Goals" },
  { value: "payments", label: "Payments" },
];
const SPENDING = (cats: string[]) => cats.filter((c) => !["Income", "Refunds", "Transfers"].includes(c));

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
  return { busy, error, run, setError };
}

function Failure({ error }: { error: ApiError | null }) {
  if (!error) return null;
  return (
    <div className="mt-3">
      <Alert requestId={error.requestId}>{error.message}</Alert>
    </div>
  );
}

function Loading<T>({ state, children }: { state: ReturnType<typeof useAsync<T>>; children: (data: T) => React.ReactNode }) {
  if (state.status === "loading") return <Skeleton className="h-40" />;
  if (state.status === "error") return <Alert requestId={state.error.requestId}>{state.error.message}</Alert>;
  return <>{children(state.data as T)}</>;
}

function Field({ label, children, hint }: { label: string; children: (id: string) => React.ReactNode; hint?: string }) {
  const id = useId();
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label htmlFor={id} className={LABEL}>
        {label}
      </label>
      {children(id)}
      {hint && <p className="text-[12px] text-muted">{hint}</p>}
    </div>
  );
}

function Bar({ percent, tone = "accent", label }: { percent: number; tone?: "accent" | "success" | "warning" | "danger"; label: string }) {
  const p = Math.max(0, Math.min(percent, 100));
  const colour = { accent: "bg-accent", success: "bg-success", warning: "bg-warning", danger: "bg-danger" }[tone];
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(percent)}
      className="h-2 w-full overflow-hidden rounded-full bg-surface-2"
    >
      <div className={cn("h-full rounded-full", colour)} style={{ width: `${p}%` }} />
    </div>
  );
}

function MonthPicker({ month, setMonth, max }: { month: string; setMonth: (m: string) => void; max: string }) {
  return (
    <div className="inline-flex items-center gap-1" role="group" aria-label="Month">
      <Button variant="ghost" className="h-9 px-2" aria-label="Previous month" onClick={() => setMonth(shiftMonth(month, -1))}>
        <ChevronLeft className="size-4" aria-hidden />
      </Button>
      <span className="min-w-36 text-center text-sm font-medium text-ink" aria-live="polite">
        {monthLabel(month)}
      </span>
      <Button
        variant="ghost"
        className="h-9 px-2"
        aria-label="Next month"
        disabled={month >= max}
        onClick={() => setMonth(shiftMonth(month, 1))}
      >
        <ChevronRight className="size-4" aria-hidden />
      </Button>
    </div>
  );
}

function Stat({ label, value, sub, tone }: { label: string; value: string; sub?: string; tone?: "success" | "danger" }) {
  return (
    <Panel className="p-4">
      <p className="text-[13px] text-ink-2">{label}</p>
      <p className={cn("mt-1 text-2xl font-semibold tracking-tight text-ink", tone === "success" && "text-success", tone === "danger" && "text-danger")}>
        {value}
      </p>
      {sub && <p className="mt-0.5 text-[12px] text-muted">{sub}</p>}
    </Panel>
  );
}

// ---------------------------------------------------------------------------------------- overview

function OverviewTab({ month, onImport }: { month: string; onImport: () => void }) {
  const s = useAsync(() => finance.summary(month), [month]);
  const trend = useAsync(() => finance.trend(6), []);
  const act = useAction();
  const download = () =>
    act.run("export", async () => {
      const { blob, filename } = await finance.exportCsv();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
    });
  return (
    <Loading state={s}>
      {(d) => {
        if (!d.transactions)
          return (
            <EmptyState icon={<Wallet className="size-8" aria-hidden />} title={`No transactions in ${monthLabel(month)}`}>
              <p>Import a bank statement (CSV or PDF) or add a cash entry to see your spending here.</p>
              <div className="mt-4">
                <Button onClick={onImport}>Import a statement</Button>
              </div>
            </EmptyState>
          );
        const spentChange = change(d.spent, d.previous.spent);
        const maxCat = Math.max(...d.categories.map((c) => c.spent), 1);
        return (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Stat label="Money in" value={inr(d.income, { whole: true })} sub="income, excluding refunds and transfers" />
              <Stat
                label="Spent"
                value={inr(d.spent, { whole: true })}
                sub={spentChange === null ? "no data for the month before" : `${spentChange > 0 ? "+" : ""}${spentChange}% vs ${monthLabel(d.previous.month)}`}
              />
              <Stat label="Saved" value={inr(d.net, { whole: true })} tone={d.net >= 0 ? "success" : "danger"} sub="money in − spending + refunds" />
              <Stat label="Savings rate" value={d.savings_rate === null ? "—" : `${d.savings_rate}%`} sub={`${d.transactions} transactions`} />
            </div>
            {d.insights.length > 0 && (
              <Panel>
                <h2 className="text-base font-semibold text-ink">What stands out</h2>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink">
                  {d.insights.map((i) => (
                    <li key={i}>{i}</li>
                  ))}
                </ul>
              </Panel>
            )}
            <div className="grid gap-4 lg:grid-cols-2">
              <Panel>
                <h2 className="text-base font-semibold text-ink">Spending by category</h2>
                <ul className="mt-3 space-y-3">
                  {d.categories.map((c) => (
                    <li key={c.category}>
                      <div className="flex items-baseline justify-between gap-2 text-sm">
                        <span className="text-ink">{c.category}</span>
                        <span className="tabular-nums text-ink">
                          {inr(c.spent, { whole: true })}
                          {c.budget ? <span className="text-muted"> / {inr(c.budget, { whole: true })}</span> : null}
                        </span>
                      </div>
                      <div className="mt-1">
                        <Bar
                          percent={(c.spent * 100) / (c.budget || maxCat)}
                          tone={c.budget && c.spent > c.budget ? "danger" : "accent"}
                          label={`${c.category}: ${c.share}% of spending`}
                        />
                      </div>
                    </li>
                  ))}
                </ul>
              </Panel>
              <div className="space-y-4">
                <Panel>
                  <h2 className="text-base font-semibold text-ink">Top merchants</h2>
                  <ol className="mt-2 space-y-1 text-sm">
                    {d.top_merchants.map((m) => (
                      <li key={m.merchant} className="flex justify-between gap-3">
                        <span className="truncate text-ink">{m.merchant}</span>
                        <span className="tabular-nums text-ink-2">{inr(m.spent, { whole: true })}</span>
                      </li>
                    ))}
                  </ol>
                </Panel>
                {d.unusual.length > 0 && (
                  <Panel>
                    <h2 className="text-base font-semibold text-ink">Unusual payments</h2>
                    <ul className="mt-2 space-y-1.5 text-sm">
                      {d.unusual.map((u) => (
                        <li key={u.id}>
                          <span className="text-ink">
                            {dayLabel(u.date)} · {u.merchant} · {inr(u.amount)}
                          </span>
                          <span className="block text-[13px] text-muted">{u.why}</span>
                        </li>
                      ))}
                    </ul>
                  </Panel>
                )}
              </div>
            </div>
            <Panel>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-semibold text-ink">Last six months</h2>
                <Button variant="outline" onClick={download} loading={act.busy === "export"}>
                  <Download className="size-4" aria-hidden /> Export CSV
                </Button>
              </div>
              <Loading state={trend}>
                {(t) => (
                  <div className="mt-3 overflow-x-auto">
                    <table className="w-full min-w-[480px] text-sm">
                      <caption className="sr-only">Income, spending and savings per month</caption>
                      <thead>
                        <tr className="text-left text-[13px] text-ink-2">
                          <th scope="col" className="py-1.5 font-medium">Month</th>
                          <th scope="col" className="py-1.5 text-right font-medium">Money in</th>
                          <th scope="col" className="py-1.5 text-right font-medium">Spent</th>
                          <th scope="col" className="py-1.5 text-right font-medium">Saved</th>
                        </tr>
                      </thead>
                      <tbody>
                        {t.map((p) => (
                          <tr key={p.month} className="border-t border-border">
                            <th scope="row" className="py-1.5 text-left font-normal text-ink">{monthLabel(p.month)}</th>
                            <td className="py-1.5 text-right tabular-nums">{inrShort(p.income)}</td>
                            <td className="py-1.5 text-right tabular-nums">{inrShort(p.spent)}</td>
                            <td className={cn("py-1.5 text-right tabular-nums", p.net < 0 && "text-danger")}>{inrShort(p.net)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Loading>
              <Failure error={act.error} />
            </Panel>
            <p className="text-[13px] text-muted">{d.note}</p>
          </div>
        );
      }}
    </Loading>
  );
}

// ------------------------------------------------------------------------------------ transactions

function AddEntry({ info, onAdded }: { info: Overview; onAdded: () => void }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ date: info.today, amount: "", direction: "debit" as Direction, description: "", category: "" });
  const act = useAction();
  const save = async () => {
    const amount = rupees(form.amount);
    if (!amount) return act.setError(new ApiError({ type: "x", title: "Amount", status: 422, detail: "Enter an amount in rupees." }));
    const ok = await act.run("add", () => finance.addTransaction({ ...form, amount, category: form.category || undefined }));
    if (ok) {
      setForm({ ...form, amount: "", description: "" });
      setOpen(false);
      onAdded();
    }
  };
  if (!open)
    return (
      <Button variant="outline" onClick={() => setOpen(true)}>
        Add an entry
      </Button>
    );
  return (
    <Panel className="w-full">
      <h2 className="text-base font-semibold text-ink">Add an entry</h2>
      <p className="mt-0.5 text-[13px] text-muted">For cash and anything your statements do not show. Never type PINs, OTPs or passwords here.</p>
      <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Field label="Date">{(id) => <input id={id} type="date" className={INPUT} max={info.today} value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} />}</Field>
        <Field label="Amount (₹)">
          {(id) => <input id={id} inputMode="decimal" className={INPUT} value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} placeholder="250" />}
        </Field>
        <Field label="Money">
          {(id) => (
            <select id={id} className={INPUT} value={form.direction} onChange={(e) => setForm({ ...form, direction: e.target.value as Direction })}>
              <option value="debit">Out (spent)</option>
              <option value="credit">In (received)</option>
            </select>
          )}
        </Field>
        <Field label="Description">
          {(id) => <input id={id} className={INPUT} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Auto to station" />}
        </Field>
        <Field label="Category">
          {(id) => (
            <select id={id} className={INPUT} value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
              <option value="">Work it out</option>
              {info.categories.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <div className="mt-3 flex gap-2">
        <Button onClick={save} loading={act.busy === "add"} disabled={!form.description.trim() || !form.amount}>
          Save entry
        </Button>
        <Button variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
      <Failure error={act.error} />
    </Panel>
  );
}

function TxEditor({ t, categories, onDone }: { t: Transaction; categories: string[]; onDone: () => void }) {
  const [category, setCategory] = useState(t.category);
  const [similar, setSimilar] = useState(true);
  const [note, setNote] = useState(t.note);
  const [confirm, setConfirm] = useState(false);
  const act = useAction();
  const save = async (reviewed = false) => {
    const ok = await act.run("save", () =>
      finance.updateTransaction(t.id, {
        category: category !== t.category ? category : undefined,
        similar: category !== t.category ? similar : false,
        note: note !== t.note ? note : undefined,
        reviewed,
      }),
    );
    if (ok) onDone();
  };
  return (
    <div className="mt-2 rounded-[var(--radius-md)] border border-border bg-bg-elevated p-3">
      <p className="text-[13px] text-ink-2">{t.description}</p>
      <p className="mt-1 text-[12px] text-muted">Category: {t.category_reason}</p>
      {(t.needs_review || t.possible_duplicate) && (
        <p className="mt-1 text-[13px] text-warning">
          {t.possible_duplicate ? "This may repeat a manual entry for the same amount within two days. " : ""}
          {t.review_reason}
        </p>
      )}
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <Field label="Category">
          {(id) => (
            <select id={id} className={INPUT} value={category} onChange={(e) => setCategory(e.target.value)}>
              {categories.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Note">{(id) => <input id={id} className={INPUT} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
      </div>
      {category !== t.category && (
        <label className="mt-2 flex items-center gap-2 text-sm text-ink-2">
          <input type="checkbox" checked={similar} onChange={(e) => setSimilar(e.target.checked)} />
          Also use {category} for {t.merchant} from now on
        </label>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button onClick={() => save(false)} loading={act.busy === "save"}>
          Save
        </Button>
        {(t.needs_review || t.possible_duplicate) && (
          <Button variant="outline" onClick={() => save(true)}>
            Looks right
          </Button>
        )}
        <Button variant="danger" onClick={() => setConfirm(true)}>
          Delete
        </Button>
      </div>
      <Failure error={act.error} />
      {confirm && (
        <ConfirmDialog
          title="Delete this transaction?"
          confirmLabel="Delete"
          busy={act.busy === "delete"}
          onCancel={() => setConfirm(false)}
          onConfirm={async () => {
            await act.run("delete", () => finance.deleteTransaction(t.id));
            setConfirm(false);
            onDone();
          }}
        >
          {t.merchant}, {signed(t)} on {dayLabel(t.date)}. Importing the same statement again would bring it back.
        </ConfirmDialog>
      )}
    </div>
  );
}

function TransactionsTab({ month, info, reloadInfo }: { month: string; info: Overview; reloadInfo: () => void }) {
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [review, setReview] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const list = useAsync(
    () => finance.transactions(review ? { review: true } : { month, q: q.trim() || undefined, category: category || undefined }),
    [month, q, category, review],
  );
  const refresh = () => {
    setOpen(null);
    void list.reload();
    reloadInfo();
  };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Search">{(id) => <input id={id} type="search" className={`${INPUT} sm:w-64`} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Merchant or narration" />}</Field>
        <Field label="Category">
          {(id) => (
            <select id={id} className={`${INPUT} sm:w-52`} value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">All</option>
              {info.categories.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          )}
        </Field>
        <label className="flex h-10 items-center gap-2 text-sm text-ink-2">
          <input type="checkbox" checked={review} onChange={(e) => setReview(e.target.checked)} /> Only ones to check
        </label>
        <div className="ml-auto">
          <AddEntry info={info} onAdded={refresh} />
        </div>
      </div>
      <Loading state={list}>
        {(d) =>
          d.items.length === 0 ? (
            <EmptyState title={review ? "Nothing to check" : "No transactions match"}>
              {review ? "Every imported row has a clear direction and no likely duplicate." : "Try another month, search or category."}
            </EmptyState>
          ) : (
            <Panel className="p-0">
              <p className="border-b border-border px-4 py-2 text-[13px] text-ink-2">
                {d.total} transaction{d.total === 1 ? "" : "s"}
                {d.total > d.items.length ? `, showing ${d.items.length}` : ""}
              </p>
              <ul>
                {d.items.map((t) => (
                  <li key={t.id} className="border-b border-border px-4 py-2.5 last:border-0">
                    <button
                      type="button"
                      className="flex w-full items-center gap-3 text-left"
                      aria-expanded={open === t.id}
                      onClick={() => setOpen(open === t.id ? null : t.id)}
                    >
                      <span className="w-14 shrink-0 text-[13px] text-muted">{dayLabel(t.date)}</span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-sm text-ink">{t.merchant}</span>
                        <span className="flex flex-wrap items-center gap-1.5 text-[12px] text-muted">
                          {t.category} · {SOURCE_LABEL[t.category_source]}
                          {t.account ? ` · ${t.account}` : ""}
                          {(t.needs_review || t.possible_duplicate) && <Badge tone="warning">check</Badge>}
                        </span>
                      </span>
                      <span className={cn("shrink-0 tabular-nums text-sm", t.direction === "credit" ? "text-success" : "text-ink")}>{signed(t)}</span>
                    </button>
                    {open === t.id && <TxEditor t={t} categories={info.categories} onDone={refresh} />}
                  </li>
                ))}
              </ul>
            </Panel>
          )
        }
      </Loading>
    </div>
  );
}

// ------------------------------------------------------------------------------------------- import

function ImportTab({ info, reloadInfo }: { info: Overview; reloadInfo: () => void }) {
  const [account, setAccount] = useState(info.accounts[0]?.name ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportResult | null>(null);
  const [done, setDone] = useState<ImportResult | null>(null);
  const [undo, setUndo] = useState<string | null>(null);
  const [erase, setErase] = useState(false);
  const [phrase, setPhrase] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const history = useAsync(() => finance.imports(), []);
  const act = useAction();
  const listId = useId();

  const choose = (f: File | null) => {
    setPreview(null);
    setDone(null);
    act.setError(null);
    if (f) {
      const problem = fileProblem(f);
      if (problem) {
        act.setError(new ApiError({ type: "x", title: "File", status: 422, detail: problem }));
        setFile(null);
        return;
      }
    }
    setFile(f);
  };
  const runPreview = async () => {
    if (!file) return;
    const r = await act.run("preview", () => finance.importFile(file, account.trim(), true));
    if (r) setPreview(r);
  };
  const commit = async () => {
    if (!file) return;
    const r = await act.run("commit", () => finance.importFile(file, account.trim(), false));
    if (r) {
      setDone(r);
      setPreview(null);
      setFile(null);
      if (inputRef.current) inputRef.current.value = "";
      void history.reload();
      reloadInfo();
    }
  };

  return (
    <div className="space-y-4">
      <Panel>
        <h2 className="text-base font-semibold text-ink">Import a statement</h2>
        <p className="mt-1 text-sm text-ink-2">
          Download a statement from your bank&apos;s website or app as CSV (best) or PDF, then choose it here. JARVIS reads it on this
          computer, keeps the transactions with account and reference numbers masked, and does not keep the file.
        </p>
        <div className="mt-4 grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
          <Field label="Account nickname" hint="For example “HDFC savings”. No account numbers.">
            {(id) => (
              <>
                <input id={id} className={INPUT} list={listId} value={account} onChange={(e) => setAccount(e.target.value)} placeholder="HDFC savings" />
                <datalist id={listId}>
                  {info.accounts.map((a) => (
                    <option key={a.id} value={a.name} />
                  ))}
                </datalist>
              </>
            )}
          </Field>
          <Field label="Statement file (CSV or PDF, up to 5 MB)">
            {(id) => (
              <input
                id={id}
                ref={inputRef}
                type="file"
                accept=".csv,.pdf,.txt,text/csv,application/pdf"
                className="text-sm text-ink-2 file:mr-3 file:h-10 file:rounded-[var(--radius-md)] file:border file:border-border-strong file:bg-transparent file:px-3 file:text-sm file:text-ink"
                onChange={(e) => choose(e.target.files?.[0] ?? null)}
              />
            )}
          </Field>
          <Button onClick={runPreview} loading={act.busy === "preview"} disabled={!file || !account.trim()}>
            <FileUp className="size-4" aria-hidden /> Check file
          </Button>
        </div>
        <Failure error={act.error} />
        {done && (
          <p className="mt-3 text-sm text-success" role="status">
            Imported {done.added} new transaction{done.added === 1 ? "" : "s"} into {done.account}
            {done.duplicates ? `; ${done.duplicates} already there were skipped` : ""}.
          </p>
        )}
      </Panel>

      {preview && (
        <Panel>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-ink">Check before importing</h2>
              <p className="mt-1 text-sm text-ink-2">
                {preview.format}: {preview.rows} transactions
                {preview.first_date ? ` from ${dayLabel(preview.first_date)} to ${dayLabel(preview.last_date ?? preview.first_date)}` : ""}.
              </p>
              <ul className="mt-1 flex flex-wrap gap-2 text-[13px]">
                <li><Badge tone="success">{preview.new} new</Badge></li>
                {preview.duplicates > 0 && <li><Badge>{preview.duplicates} already imported</Badge></li>}
                {preview.needs_review > 0 && <li><Badge tone="warning">{preview.needs_review} to check</Badge></li>}
                {preview.possible_duplicates > 0 && <li><Badge tone="warning">{preview.possible_duplicates} may repeat a manual entry</Badge></li>}
                {preview.skipped.length > 0 && <li><Badge>{preview.skipped.length} lines skipped</Badge></li>}
              </ul>
            </div>
            <div className="flex gap-2">
              <Button onClick={commit} loading={act.busy === "commit"} disabled={!preview.new}>
                Import {preview.new} transaction{preview.new === 1 ? "" : "s"}
              </Button>
              <Button variant="ghost" onClick={() => setPreview(null)}>
                Cancel
              </Button>
            </div>
          </div>
          <div className="mt-3 max-h-96 overflow-auto">
            <table className="w-full min-w-[560px] text-sm">
              <caption className="sr-only">Transactions found in the file</caption>
              <thead>
                <tr className="text-left text-[13px] text-ink-2">
                  <th scope="col" className="py-1.5 font-medium">Date</th>
                  <th scope="col" className="py-1.5 font-medium">Merchant</th>
                  <th scope="col" className="py-1.5 font-medium">Category</th>
                  <th scope="col" className="py-1.5 text-right font-medium">Amount</th>
                </tr>
              </thead>
              <tbody>
                {preview.preview.map((r, i) => (
                  <tr key={i} className={cn("border-t border-border", r.duplicate && "opacity-50")}>
                    <td className="py-1.5 text-ink-2">{dayLabel(r.date)}</td>
                    <td className="py-1.5 text-ink">
                      {r.merchant}
                      {r.duplicate && <span className="ml-1.5 text-[12px] text-muted">(already imported)</span>}
                      {r.needs_review && <span className="block text-[12px] text-warning">{r.needs_review}</span>}
                    </td>
                    <td className="py-1.5 text-ink-2" title={r.category_reason}>{r.category}</td>
                    <td className={cn("py-1.5 text-right tabular-nums", r.direction === "credit" && "text-success")}>{signed(r)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {preview.skipped.length > 0 && (
            <details className="mt-3 text-[13px] text-ink-2">
              <summary className="cursor-pointer">Skipped lines</summary>
              <ul className="mt-1 space-y-0.5">
                {preview.skipped.map((s) => (
                  <li key={s.line}>
                    Line {s.line}: {s.reason} <span className="text-muted">{s.text}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </Panel>
      )}

      <Panel>
        <h2 className="text-base font-semibold text-ink">Imports</h2>
        <Loading state={history}>
          {(items) =>
            items.length === 0 ? (
              <p className="mt-2 text-sm text-ink-2">Nothing imported yet.</p>
            ) : (
              <ul className="mt-2 divide-y divide-border">
                {items.map((i) => (
                  <li key={i.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                    <span className="min-w-0">
                      <span className="block truncate text-ink">{i.file}</span>
                      <span className="text-[12px] text-muted">
                        {i.account} · {i.added} added, {i.duplicates} duplicates · {i.format}
                      </span>
                    </span>
                    <Button variant="ghost" onClick={() => setUndo(i.id)}>
                      Undo
                    </Button>
                  </li>
                ))}
              </ul>
            )
          }
        </Loading>
      </Panel>

      <Panel>
        <h2 className="text-base font-semibold text-ink">Where to get statements</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-2">
          <li>Net banking or your bank&apos;s app: Accounts → Statement → choose the period → download as CSV or Excel (save Excel as CSV).</li>
          <li>
            Google Pay has no API for personal use. Your bank statement already shows UPI payments made through it. Google Pay&apos;s own
            statement download has not been tested with JARVIS yet; if it does not import, use the bank statement.
          </li>
          <li>Password-protected PDFs: open in your PDF viewer and save or print a copy without the password. JARVIS never asks for it.</li>
          <li>JARVIS never needs your net banking login, UPI PIN or OTPs, and will refuse to store them.</li>
        </ul>
      </Panel>

      <Panel>
        <h2 className="text-base font-semibold text-ink">Erase finance data</h2>
        <p className="mt-1 text-sm text-ink-2">Deletes every transaction, import, budget, goal, rule and prepared payment. This cannot be undone.</p>
        <Button variant="danger" className="mt-3" onClick={() => setErase(true)}>
          Erase all finance data
        </Button>
      </Panel>

      {undo && (
        <ConfirmDialog
          title="Undo this import?"
          confirmLabel="Undo import"
          busy={act.busy === "undo"}
          onCancel={() => setUndo(null)}
          onConfirm={async () => {
            await act.run("undo", () => finance.undoImport(undo));
            setUndo(null);
            void history.reload();
            reloadInfo();
          }}
        >
          Every transaction that came from this file is removed. You can import it again later.
        </ConfirmDialog>
      )}
      {erase && (
        <ConfirmDialog
          title="Erase all finance data?"
          confirmLabel="Erase everything"
          busy={act.busy === "erase"}
          confirmDisabled={phrase !== ERASE_PHRASE}
          onCancel={() => {
            setErase(false);
            setPhrase("");
          }}
          onConfirm={async () => {
            await act.run("erase", () => finance.erase());
            setErase(false);
            setPhrase("");
            void history.reload();
            reloadInfo();
          }}
        >
          <p>Type {ERASE_PHRASE} to confirm.</p>
          <input aria-label={`Type ${ERASE_PHRASE} to confirm`} className={`${INPUT} mt-2`} value={phrase} onChange={(e) => setPhrase(e.target.value)} />
        </ConfirmDialog>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ budgets

function BudgetsTab({ month, info }: { month: string; info: Overview }) {
  const b = useAsync(() => finance.budgets(month), [month]);
  const [form, setForm] = useState({ category: "Food & dining", amount: "", thisMonth: false });
  const act = useAction();
  const save = async (category: string, amount: number, only?: boolean) => {
    const ok = await act.run("budget", () => finance.setBudget(category, amount, only ? month : undefined));
    if (ok) {
      setForm({ ...form, amount: "" });
      void b.reload();
    }
  };
  return (
    <div className="space-y-4">
      <Panel>
        <h2 className="text-base font-semibold text-ink">Set a monthly budget</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-[1fr_1fr_auto_auto] sm:items-end">
          <Field label="Category">
            {(id) => (
              <select id={id} className={INPUT} value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                {SPENDING(info.categories).map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            )}
          </Field>
          <Field label="Amount per month (₹)">
            {(id) => <input id={id} inputMode="decimal" className={INPUT} value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} placeholder="5000" />}
          </Field>
          <label className="flex h-10 items-center gap-2 text-sm text-ink-2">
            <input type="checkbox" checked={form.thisMonth} onChange={(e) => setForm({ ...form, thisMonth: e.target.checked })} /> Only {monthLabel(month)}
          </label>
          <Button
            loading={act.busy === "budget"}
            disabled={!rupees(form.amount)}
            onClick={() => save(form.category, rupees(form.amount) ?? 0, form.thisMonth)}
          >
            Save budget
          </Button>
        </div>
        <p className="mt-2 text-[12px] text-muted">You get one notification at 80% and one when a budget is exceeded, each month.</p>
        <Failure error={act.error} />
      </Panel>
      <Loading state={b}>
        {(d) =>
          d.items.length === 0 ? (
            <EmptyState icon={<IndianRupee className="size-8" aria-hidden />} title="No budgets yet">
              Set one above, or ask JARVIS: “Set a ₹5,000 food budget”.
            </EmptyState>
          ) : (
            <Panel>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-base font-semibold text-ink">{monthLabel(d.month)}</h2>
                <p className="text-[13px] text-ink-2">
                  {inr(d.total_spent_in_budgeted, { whole: true })} of {inr(d.total_budget, { whole: true })} · unbudgeted spending{" "}
                  {inr(d.unbudgeted_spending, { whole: true })}
                </p>
              </div>
              <ul className="mt-3 space-y-4">
                {d.items.map((i) => (
                  <li key={i.category}>
                    <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm">
                      <span className="flex items-center gap-2 text-ink">
                        {i.category}
                        <Badge tone={BUDGET_TONE[i.state]}>{i.percent}%</Badge>
                        {!i.every_month && <Badge>this month only</Badge>}
                      </span>
                      <span className="tabular-nums text-ink-2">
                        {inr(i.spent, { whole: true })} of {inr(i.budget, { whole: true })} ·{" "}
                        {i.remaining >= 0 ? `${inr(i.remaining, { whole: true })} left` : `${inr(-i.remaining, { whole: true })} over`}
                      </span>
                    </div>
                    <div className="mt-1.5 flex items-center gap-3">
                      <Bar percent={i.percent} tone={i.state === "over" ? "danger" : i.state === "warning" ? "warning" : "success"} label={`${i.category} budget used`} />
                      <Button variant="ghost" className="h-8 shrink-0 px-2 text-[13px]" onClick={() => save(i.category, 0, !i.every_month)}>
                        Remove
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            </Panel>
          )
        }
      </Loading>
    </div>
  );
}

// ---------------------------------------------------------------------------------------- recurring

function RecurringTab() {
  const r = useAsync(() => finance.recurring(), []);
  const [form, setForm] = useState({ name: "", amount: "", cadence: "monthly" as Cadence, next_due: "" });
  const act = useAction();
  const add = async () => {
    const amount = rupees(form.amount);
    if (!amount) return;
    const ok = await act.run("add", () => finance.addRecurring({ ...form, amount, next_due: form.next_due || null }));
    if (ok) {
      setForm({ name: "", amount: "", cadence: "monthly", next_due: "" });
      void r.reload();
    }
  };
  return (
    <div className="space-y-4">
      <Loading state={r}>
        {(d) =>
          d.items.length === 0 ? (
            <EmptyState icon={<Repeat className="size-8" aria-hidden />} title="No recurring payments found">
              JARVIS looks for the same merchant charging a similar amount every week, month, quarter or year (three payments, or two
              a year apart). Import a few months of statements, or add one below.
            </EmptyState>
          ) : (
            <Panel>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-base font-semibold text-ink">Recurring payments</h2>
                <p className="text-[13px] text-ink-2">
                  About {inr(d.monthly_total, { whole: true })} a month · subscriptions {inr(d.subscriptions_monthly, { whole: true })}
                </p>
              </div>
              <ul className="mt-3 divide-y divide-border">
                {d.items.map((i) => (
                  <li key={i.key} className="flex flex-wrap items-center gap-3 py-2.5">
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-2 text-sm text-ink">
                        {i.name}
                        <Badge tone={i.kind === "subscription" ? "accent" : "neutral"}>{i.kind}</Badge>
                        {i.overdue && <Badge tone="warning">overdue?</Badge>}
                      </span>
                      <span className="text-[12px] text-muted">
                        {inr(i.amount)} {i.cadence}
                        {i.next_due ? ` · next about ${dayLabel(i.next_due)}` : ""} · {i.why}
                      </span>
                    </span>
                    <span className="tabular-nums text-sm text-ink-2">{inr(i.monthly_cost, { whole: true })}/mo</span>
                    {i.source === "detected" ? (
                      <Button variant="ghost" className="h-8 px-2 text-[13px]" onClick={() => act.run("ignore", () => finance.ignoreRecurring(i.key, i.name)).then(() => r.reload())}>
                        Not recurring
                      </Button>
                    ) : (
                      <Button variant="ghost" className="h-8 px-2 text-[13px]" onClick={() => act.run("del", () => finance.deleteRecurring(i.id ?? "")).then(() => r.reload())}>
                        Remove
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            </Panel>
          )
        }
      </Loading>
      <Panel>
        <h2 className="text-base font-semibold text-ink">Add a recurring payment</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_1fr_1fr_auto] lg:items-end">
          <Field label="Name">{(id) => <input id={id} className={INPUT} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Gym membership" />}</Field>
          <Field label="Amount (₹)">{(id) => <input id={id} inputMode="decimal" className={INPUT} value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />}</Field>
          <Field label="How often">
            {(id) => (
              <select id={id} className={INPUT} value={form.cadence} onChange={(e) => setForm({ ...form, cadence: e.target.value as Cadence })}>
                <option value="weekly">Weekly</option>
                <option value="monthly">Monthly</option>
                <option value="quarterly">Quarterly</option>
                <option value="yearly">Yearly</option>
              </select>
            )}
          </Field>
          <Field label="Next due">{(id) => <input id={id} type="date" className={INPUT} value={form.next_due} onChange={(e) => setForm({ ...form, next_due: e.target.value })} />}</Field>
          <Button onClick={add} loading={act.busy === "add"} disabled={!form.name.trim() || !rupees(form.amount)}>
            Add
          </Button>
        </div>
        <Failure error={act.error} />
      </Panel>
    </div>
  );
}

// -------------------------------------------------------------------------------------------- goals

function GoalsTab() {
  const g = useAsync(() => finance.goals(), []);
  const [form, setForm] = useState({ name: "", target: "", saved: "", target_date: "" });
  const [adding, setAdding] = useState<Record<string, string>>({});
  const act = useAction();
  const add = async () => {
    const target = rupees(form.target);
    if (!target) return;
    const ok = await act.run("add", () =>
      finance.addGoal({ name: form.name, target, saved: rupees(form.saved) ?? 0, target_date: form.target_date || null }),
    );
    if (ok) {
      setForm({ name: "", target: "", saved: "", target_date: "" });
      void g.reload();
    }
  };
  return (
    <div className="space-y-4">
      <Loading state={g}>
        {(d) => (
          <>
            {d.items.length === 0 ? (
              <EmptyState icon={<PiggyBank className="size-8" aria-hidden />} title="No savings goals yet">
                Add one below: JARVIS shows how much to set aside each month and whether your recent savings keep pace.
              </EmptyState>
            ) : (
              <div className="grid gap-4 lg:grid-cols-2">
                {d.items.map((goal) => (
                  <Panel key={goal.id}>
                    <div className="flex items-start justify-between gap-2">
                      <h2 className="text-base font-semibold text-ink">{goal.name}</h2>
                      <Badge tone={GOAL_TONE[goal.state]}>{goal.state}</Badge>
                    </div>
                    <p className="mt-1 text-sm text-ink-2">
                      {inr(goal.saved, { whole: true })} of {inr(goal.target, { whole: true })}
                      {goal.target_date ? ` by ${dayLabel(goal.target_date)} ${goal.target_date.slice(0, 4)}` : ""}
                    </p>
                    <div className="mt-2">
                      <Bar percent={goal.percent} tone={goal.state === "done" ? "success" : "accent"} label={`${goal.name} progress`} />
                    </div>
                    {goal.per_month !== null && goal.remaining > 0 && (
                      <p className="mt-2 text-[13px] text-ink-2">
                        Set aside about {inr(goal.per_month, { whole: true })} a month for {goal.months_left} month{goal.months_left === 1 ? "" : "s"}.
                      </p>
                    )}
                    <div className="mt-3 flex flex-wrap items-end gap-2">
                      <Field label="Add savings (₹)">
                        {(id) => (
                          <input
                            id={id}
                            inputMode="decimal"
                            className={`${INPUT} w-36`}
                            value={adding[goal.id] ?? ""}
                            onChange={(e) => setAdding({ ...adding, [goal.id]: e.target.value })}
                          />
                        )}
                      </Field>
                      <Button
                        variant="outline"
                        disabled={!rupees(adding[goal.id] ?? "")}
                        onClick={async () => {
                          await act.run("contribute", () => finance.contribute(goal.id, rupees(adding[goal.id] ?? "") ?? 0));
                          setAdding({ ...adding, [goal.id]: "" });
                          void g.reload();
                        }}
                      >
                        Add
                      </Button>
                      <Button variant="ghost" onClick={() => act.run("del", () => finance.deleteGoal(goal.id)).then(() => g.reload())}>
                        Remove goal
                      </Button>
                    </div>
                  </Panel>
                ))}
              </div>
            )}
            <p className="text-[13px] text-muted">
              {d.average_monthly_savings !== null
                ? `Your average savings over the last three months: ${inr(d.average_monthly_savings, { whole: true })} a month. `
                : "Import a few months of statements to compare goals with what you actually save. "}
              {d.note}
            </p>
          </>
        )}
      </Loading>
      <Panel>
        <h2 className="text-base font-semibold text-ink">Add a goal</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_1fr_1fr_auto] lg:items-end">
          <Field label="Goal">{(id) => <input id={id} className={INPUT} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Laptop" />}</Field>
          <Field label="Target (₹)">{(id) => <input id={id} inputMode="decimal" className={INPUT} value={form.target} onChange={(e) => setForm({ ...form, target: e.target.value })} />}</Field>
          <Field label="Already saved (₹)">{(id) => <input id={id} inputMode="decimal" className={INPUT} value={form.saved} onChange={(e) => setForm({ ...form, saved: e.target.value })} />}</Field>
          <Field label="By">{(id) => <input id={id} type="date" className={INPUT} value={form.target_date} onChange={(e) => setForm({ ...form, target_date: e.target.value })} />}</Field>
          <Button onClick={add} loading={act.busy === "add"} disabled={!form.name.trim() || !rupees(form.target)}>
            Add goal
          </Button>
        </div>
        <Failure error={act.error} />
      </Panel>
    </div>
  );
}

// ----------------------------------------------------------------------------------------- payments

function PaymentsTab({ reloadInfo }: { reloadInfo: () => void }) {
  const p = useAsync(() => finance.payments(), []);
  const [form, setForm] = useState({ payee: "", amount: "", upi_id: "", note: "" });
  const act = useAction();
  const prepare = async () => {
    const amount = rupees(form.amount);
    if (!amount) return;
    const ok = await act.run("prepare", () => finance.preparePayment({ ...form, amount }));
    if (ok) {
      setForm({ payee: "", amount: "", upi_id: "", note: "" });
      void p.reload();
    }
  };
  const settle = async (id: string, paid: boolean) => {
    await act.run(`settle-${id}`, () => finance.settlePayment(id, paid));
    void p.reload();
    reloadInfo();
  };
  return (
    <div className="space-y-4">
      <Panel>
        <h2 className="text-base font-semibold text-ink">Prepare a payment</h2>
        <p className="mt-1 text-sm text-ink-2">
          JARVIS never makes payments. It prepares a UPI link; you open it in your own UPI app, check the payee there and approve
          with your PIN. JARVIS never sees your PIN.
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_1fr_1fr_auto] lg:items-end">
          <Field label="Pay to">{(id) => <input id={id} className={INPUT} value={form.payee} onChange={(e) => setForm({ ...form, payee: e.target.value })} placeholder="Landlord" />}</Field>
          <Field label="Amount (₹)">{(id) => <input id={id} inputMode="decimal" className={INPUT} value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />}</Field>
          <Field label="UPI ID (optional)">{(id) => <input id={id} className={INPUT} value={form.upi_id} onChange={(e) => setForm({ ...form, upi_id: e.target.value })} placeholder="name@bank" />}</Field>
          <Field label="Note">{(id) => <input id={id} className={INPUT} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} placeholder="January rent" />}</Field>
          <Button onClick={prepare} loading={act.busy === "prepare"} disabled={!form.payee.trim() || !rupees(form.amount)}>
            Prepare
          </Button>
        </div>
        <Failure error={act.error} />
      </Panel>
      <Loading state={p}>
        {(items) =>
          items.length === 0 ? (
            <EmptyState title="No prepared payments">Prepared payments, including ones the Finance Agent prepares after your approval, appear here.</EmptyState>
          ) : (
            <Panel>
              <h2 className="text-base font-semibold text-ink">Payments</h2>
              <ul className="mt-2 divide-y divide-border">
                {items.map((x) => (
                  <li key={x.id} className="flex flex-wrap items-center gap-3 py-2.5">
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-2 text-sm text-ink">
                        {x.payee} · {inr(x.amount)}
                        <Badge tone={x.status === "paid" ? "success" : x.status === "cancelled" ? "neutral" : "accent"}>{x.status}</Badge>
                      </span>
                      <span className="text-[12px] text-muted">
                        {x.upi_id || "no UPI ID"}
                        {x.note ? ` · ${x.note}` : ""} · prepared by {x.created_by === "owner" ? "you" : `the ${x.created_by} agent`}
                      </span>
                    </span>
                    {x.status === "prepared" && (
                      <div className="flex flex-wrap gap-2">
                        {x.upi_link && (
                          <a
                            href={x.upi_link}
                            className="inline-flex h-10 items-center rounded-[var(--radius-md)] border border-border-strong px-4 text-sm text-ink hover:bg-surface-hover"
                          >
                            Open in UPI app
                          </a>
                        )}
                        <Button variant="outline" loading={act.busy === `settle-${x.id}`} onClick={() => settle(x.id, true)}>
                          I paid it
                        </Button>
                        <Button variant="ghost" onClick={() => settle(x.id, false)}>
                          Cancel
                        </Button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-[12px] text-muted">“I paid it” records the payment as spending today. The UPI link opens on a phone or a computer with a UPI app.</p>
            </Panel>
          )
        }
      </Loading>
    </div>
  );
}

// --------------------------------------------------------------------------------------------- page

export function FinanceView() {
  const info = useAsync(() => finance.overview(), []);
  const [tab, setTab] = useState<Tab>("overview");
  const [month, setMonth] = useState<string | null>(null);
  const { reload } = info;
  const reloadInfo = useCallback(() => void reload(), [reload]);
  const current = info.status === "ready" ? info.data.today.slice(0, 7) : null;
  const shown = month ?? (info.status === "ready" ? (info.data.last_date ?? info.data.today).slice(0, 7) : null);
  return (
    <div>
      <PageHeader
        title="Finance"
        description="Spending, budgets, subscriptions and savings from the statements you import. JARVIS never connects to your bank and never moves money."
      />
      <Loading state={info}>
        {(d) => (
          <div className="space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="max-w-full overflow-x-auto [&_button]:whitespace-nowrap">
                <Segmented label="Finance section" value={tab} onChange={setTab} options={TABS} />
              </div>
              {["overview", "transactions", "budgets"].includes(tab) && shown && current && (
                <MonthPicker month={shown} setMonth={setMonth} max={current} />
              )}
            </div>
            {d.transactions === 0 && tab === "overview" ? (
              <EmptyState icon={<Wallet className="size-8" aria-hidden />} title="Start with a statement">
                <p>
                  Download a statement from your bank as CSV or PDF and import it. JARVIS sorts the transactions into categories, finds
                  subscriptions and shows where your money goes. You can also add cash entries by hand.
                </p>
                <div className="mt-4 flex flex-wrap justify-center gap-2">
                  <Button onClick={() => setTab("import")}>Import a statement</Button>
                  <Button variant="outline" onClick={() => setTab("transactions")}>
                    Add an entry
                  </Button>
                </div>
              </EmptyState>
            ) : (
              <>
                {tab === "overview" && shown && <OverviewTab month={shown} onImport={() => setTab("import")} />}
                {tab === "transactions" && shown && <TransactionsTab month={shown} info={d} reloadInfo={reloadInfo} />}
                {tab === "import" && <ImportTab info={d} reloadInfo={reloadInfo} />}
                {tab === "budgets" && current && <BudgetsTab month={shown ?? current} info={d} />}
                {tab === "recurring" && <RecurringTab />}
                {tab === "goals" && <GoalsTab />}
                {tab === "payments" && <PaymentsTab reloadInfo={reloadInfo} />}
              </>
            )}
          </div>
        )}
      </Loading>
    </div>
  );
}
