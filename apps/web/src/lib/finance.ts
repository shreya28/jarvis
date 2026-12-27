import { ApiError, api, bytesToBase64, raw, refreshSession, toProblem } from "@/lib/api";
import type { BadgeTone } from "@/components/ui";

/** Finance (Phase 13, ADR 0014): a local ledger from statements the owner imports. Amounts are paise. */

export type Direction = "debit" | "credit";
export type Account = { id: string; name: string; kind: string; transactions: number };
export type Overview = {
  transactions: number;
  first_date: string | null;
  last_date: string | null;
  accounts: Account[];
  categories: string[];
  today: string;
};
export type Transaction = {
  id: string;
  date: string;
  amount: number;
  direction: Direction;
  description: string;
  merchant: string;
  category: string;
  category_source: "rule" | "keyword" | "default" | "owner";
  category_reason: string;
  note: string;
  source: "manual" | "csv" | "pdf" | "payment";
  account: string | null;
  account_id: string | null;
  import_id: string | null;
  needs_review: boolean;
  review_reason: string;
  possible_duplicate: boolean;
};
export type TxPage = { total: number; items: Transaction[] };
export type PreviewRow = {
  date: string;
  amount: number;
  direction: Direction;
  description: string;
  merchant: string;
  category: string;
  category_reason: string;
  duplicate: boolean;
  possible_duplicate: boolean;
  needs_review: string;
};
export type ImportResult = {
  dry_run: boolean;
  file: string;
  kind: "csv" | "pdf";
  format: string;
  account: string;
  rows: number;
  new: number;
  duplicates: number;
  needs_review: number;
  possible_duplicates: number;
  skipped: { line: number; reason: string; text: string }[];
  first_date: string | null;
  last_date: string | null;
  preview: PreviewRow[];
  import_id?: string;
  added?: number;
};
export type ImportRecord = {
  id: string;
  file: string;
  kind: string;
  format: string;
  account: string | null;
  rows: number;
  added: number;
  duplicates: number;
  skipped: number;
  first_date: string | null;
  last_date: string | null;
  created_at: string;
};
export type CategorySpend = { category: string; spent: number; share: number; previous: number; budget: number | null };
export type Summary = {
  month: string;
  transactions: number;
  income: number;
  spent: number;
  refunds: number;
  net_spent: number;
  net: number;
  savings_rate: number | null;
  previous: { month: string; income: number; spent: number; refunds: number; net_spent: number };
  categories: CategorySpend[];
  top_merchants: { merchant: string; spent: number }[];
  daily: { date: string; spent: number }[];
  unusual: (Transaction & { usual: number; why: string })[];
  largest: Transaction[];
  needs_review: number;
  insights: string[];
  note: string;
};
export type TrendPoint = { month: string; income: number; spent: number; refunds: number; net_spent: number; net: number };
export type BudgetState = "ok" | "warning" | "over";
export type BudgetItem = {
  category: string;
  budget: number;
  every_month: boolean;
  spent: number;
  remaining: number;
  percent: number;
  state: BudgetState;
};
export type Budgets = {
  month: string;
  items: BudgetItem[];
  total_budget: number;
  total_spent_in_budgeted: number;
  unbudgeted_spending: number;
};
export type Cadence = "weekly" | "monthly" | "quarterly" | "yearly";
export type Recurring = {
  id: string | null;
  key: string;
  name: string;
  amount: number;
  cadence: Cadence;
  monthly_cost: number;
  category: string;
  kind: "subscription" | "recurring";
  payments: number | null;
  last_date: string | null;
  next_due: string | null;
  overdue: boolean;
  source: "detected" | "manual";
  why: string;
};
export type RecurringList = { items: Recurring[]; monthly_total: number; subscriptions_monthly: number; ignored: string[] };
export type Goal = {
  id: string;
  name: string;
  target: number;
  saved: number;
  remaining: number;
  percent: number;
  target_date: string | null;
  months_left: number | null;
  per_month: number | null;
  state: "done" | "no date" | "unknown" | "on track" | "behind";
};
export type Goals = { items: Goal[]; average_monthly_savings: number | null; note: string };
export type Payment = {
  id: string;
  payee: string;
  upi_id: string;
  amount: number;
  note: string;
  due_date: string | null;
  status: "prepared" | "paid" | "cancelled";
  created_by: string;
  upi_link: string | null;
  transaction_id: string | null;
  how: string;
};
export type TxFilters = {
  month?: string;
  category?: string;
  q?: string;
  direction?: Direction;
  review?: boolean;
  limit?: number;
  offset?: number;
};

export const MAX_FILE_BYTES = 5 * 1024 * 1024;
export const ERASE_PHRASE = "DELETE";

// ------------------------------------------------------------------------------------------ helpers

const INR = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const INR_WHOLE = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

/** ₹1,23,456 or ₹1,234.50 from paise (Indian digit grouping). */
export function inr(paise: number, { whole = false }: { whole?: boolean } = {}): string {
  const rupees = paise / 100;
  return (whole || paise % 100 === 0 ? INR_WHOLE : INR).format(rupees);
}

/** ₹4.5 lakh, ₹1.2 crore for large figures; ₹ amount below a lakh. */
export function inrShort(paise: number): string {
  const r = Math.abs(paise) / 100;
  const sign = paise < 0 ? "-" : "";
  if (r >= 1e7) return `${sign}₹${trim(r / 1e7)} crore`;
  if (r >= 1e5) return `${sign}₹${trim(r / 1e5)} lakh`;
  return sign + inr(Math.abs(paise), { whole: true });
}

function trim(n: number): string {
  return n.toFixed(2).replace(/\.?0+$/, "");
}

/** Signed money for a transaction: −₹450 out, +₹85,000 in. */
export function signed(t: { amount: number; direction: Direction }): string {
  return `${t.direction === "debit" ? "−" : "+"}${inr(t.amount)}`;
}

export function monthOf(isoDate: string): string {
  return isoDate.slice(0, 7);
}

export function shiftMonth(month: string, n: number): string {
  const y = Number(month.slice(0, 4));
  const m = Number(month.slice(5, 7)) - 1 + n;
  const yy = y + Math.floor(m / 12);
  const mm = ((m % 12) + 12) % 12;
  return `${yy}-${String(mm + 1).padStart(2, "0")}`;
}

export function monthLabel(month: string): string {
  const d = new Date(`${month}-01T00:00:00`);
  return d.toLocaleDateString("en-IN", { month: "long", year: "numeric" });
}

export function dayLabel(isoDate: string): string {
  return new Date(`${isoDate}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

/** Percent change from previous to current, or null when there is nothing to compare. */
export function change(current: number, previous: number): number | null {
  if (!previous) return null;
  return Math.round(((current - previous) * 100) / previous);
}

export const BUDGET_TONE: Record<BudgetState, BadgeTone> = { ok: "success", warning: "warning", over: "danger" };
export const GOAL_TONE: Record<Goal["state"], BadgeTone> = {
  done: "success",
  "on track": "success",
  behind: "warning",
  unknown: "neutral",
  "no date": "neutral",
};
export const SOURCE_LABEL: Record<Transaction["category_source"], string> = {
  owner: "set by you",
  rule: "your rule",
  keyword: "auto",
  default: "auto",
};

/** Client-side check before reading a file: the server checks again. */
export function fileProblem(file: { name: string; size: number }): string | null {
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_FILE_BYTES) return "The file is larger than 5 MB: download a shorter period.";
  if (!/\.(csv|pdf|txt)$/i.test(file.name)) return "Choose a CSV or PDF statement.";
  return null;
}

/** Text the owner typed into the rupees field, as a number, or null if it is not a positive amount. */
export function rupees(text: string): number | null {
  const n = Number(text.replace(/[₹,\s]/g, ""));
  return Number.isFinite(n) && n > 0 ? n : null;
}

// ------------------------------------------------------------------------------------------ client

const F = "/api/v1/finance";
const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });
const qs = (params: Record<string, string | number | boolean | undefined>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const finance = {
  overview: () => api<Overview>(`${F}/overview`),
  async importFile(file: File, account: string, dryRun: boolean): Promise<ImportResult> {
    const content_base64 = await bytesToBase64(await file.arrayBuffer());
    return api<ImportResult>(`${F}/imports`, {
      method: "POST",
      ...json({ filename: file.name, content_base64, account, dry_run: dryRun }),
    });
  },
  imports: () => api<ImportRecord[]>(`${F}/imports`),
  undoImport: (id: string) =>
    api<{ undone: boolean; deleted: number }>(`${F}/imports/${id}/undo`, { method: "POST", ...json({ confirm: true }) }),
  transactions: (f: TxFilters = {}) => api<TxPage>(`${F}/transactions${qs({ limit: 100, ...f })}`),
  addTransaction: (body: {
    date: string;
    amount: number;
    direction: Direction;
    description: string;
    category?: string;
    account?: string;
    note?: string;
  }) => api<Transaction>(`${F}/transactions`, { method: "POST", ...json(body) }),
  updateTransaction: (id: string, body: { category?: string; note?: string; similar?: boolean; reviewed?: boolean }) =>
    api<Transaction & { also_changed: number }>(`${F}/transactions/${id}`, { method: "PATCH", ...json(body) }),
  deleteTransaction: (id: string) => api<void>(`${F}/transactions/${id}`, { method: "DELETE" }),
  summary: (month: string) => api<Summary>(`${F}/summary${qs({ month })}`),
  trend: (months = 6) => api<TrendPoint[]>(`${F}/trend${qs({ months })}`),
  budgets: (month: string) => api<Budgets>(`${F}/budgets${qs({ month })}`),
  setBudget: (category: string, amount: number, month?: string) =>
    api<{ category: string; month: string | null; amount: number }>(`${F}/budgets`, {
      method: "PUT",
      ...json({ category, amount, month: month ?? null }),
    }),
  recurring: () => api<RecurringList>(`${F}/recurring`),
  addRecurring: (body: { name: string; amount: number; cadence: Cadence; next_due?: string | null; category?: string }) =>
    api<{ id: string; name: string }>(`${F}/recurring`, { method: "POST", ...json(body) }),
  ignoreRecurring: (key: string, name: string) => api<void>(`${F}/recurring/ignore`, { method: "POST", ...json({ key, name }) }),
  deleteRecurring: (id: string) => api<void>(`${F}/recurring/${id}`, { method: "DELETE" }),
  goals: () => api<Goals>(`${F}/goals`),
  addGoal: (body: { name: string; target: number; saved?: number; target_date?: string | null }) =>
    api<{ id: string; name: string }>(`${F}/goals`, { method: "POST", ...json(body) }),
  contribute: (id: string, amount: number) =>
    api<{ id: string; saved: number }>(`${F}/goals/${id}/contributions`, { method: "POST", ...json({ amount }) }),
  deleteGoal: (id: string) => api<void>(`${F}/goals/${id}`, { method: "DELETE" }),
  payments: () => api<Payment[]>(`${F}/payments`),
  preparePayment: (body: { payee: string; amount: number; upi_id?: string; note?: string; due_date?: string | null }) =>
    api<Payment>(`${F}/payments`, { method: "POST", ...json(body) }),
  settlePayment: (id: string, paid: boolean, account = "") =>
    api<Payment>(`${F}/payments/${id}/settle`, { method: "POST", ...json({ paid, record: true, account }) }),
  erase: () => api<Record<string, number>>(`${F}/erase`, { method: "POST", ...json({ confirm: ERASE_PHRASE }) }),
  async exportCsv(start?: string, end?: string): Promise<{ blob: Blob; filename: string }> {
    const path = `${F}/export.csv${qs({ start, end })}`;
    let res = await raw(path);
    if (res.status === 401 && (await refreshSession())) res = await raw(path);
    if (!res.ok) throw new ApiError(await toProblem(res));
    return { blob: await res.blob(), filename: "jarvis-transactions.csv" };
  },
};
