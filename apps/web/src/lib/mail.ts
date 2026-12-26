import { api } from "@/lib/api";

/** Gmail (Phase 11, ADR 0012): connection, triaged inbox, threads, drafts, approval-gated sending, follow-ups. */

export type MailStatus = {
  configured: boolean;
  connected: boolean;
  needs_reconnect: boolean;
  email: string | null;
  connected_at: string | null;
  last_sync_at: string | null;
  last_error: string | null;
  sync_days: number;
  setup_note: string | null;
};

export type Priority = "high" | "normal" | "low";
export type Deadline = { date: string; phrase: string };

export type MailMessage = {
  id: string;
  thread_id: string;
  from: string;
  from_addr: string;
  subject: string;
  snippet: string;
  received_at: string;
  unread: boolean;
  from_me: boolean;
  category: string;
  priority: Priority;
  reasons: string[];
  deadlines: Deadline[];
  next_deadline: string | null;
  days_left: number | null;
  needs_reply: boolean;
};

export type SearchHit = Pick<MailMessage, "id" | "thread_id" | "from" | "from_addr" | "subject" | "snippet" | "received_at"> & {
  category: string | null;
  priority: Priority | null;
};

export type Waiting = { thread_id: string; subject: string; to: string[]; sent_at: string; days: number };

export type FollowUp = {
  id: string;
  thread_id: string;
  subject: string;
  note: string;
  due_at: string;
  status: "open" | "done" | "replied";
  overdue: boolean;
  created_by: string;
};

export type Attention = { messages: MailMessage[]; waiting_for_reply: Waiting[]; follow_ups_due: FollowUp[] };

export type ThreadMessage = {
  id: string;
  from: string;
  from_addr: string;
  from_me: boolean;
  to: string[];
  cc: string[];
  subject: string;
  date: string;
  text: string;
  deadlines: Deadline[];
};

export type Thread = { thread_id: string; subject: string; messages: ThreadMessage[]; owner: string };

export type Analysis = {
  thread_id: string;
  subject: string;
  messages: number;
  participants: string[];
  deadlines: Deadline[];
  analysis: string;
  model: string | null;
  note: string | null;
};

export type Summary = {
  summary: string;
  generated_by: "model" | "rules";
  model: string | null;
  sources: { n: number; id: string; thread_id: string; subject: string; from: string }[];
  total: number;
};

export type Draft = {
  id: string;
  thread_id: string | null;
  to: string[];
  subject: string;
  body: string;
  status: "draft" | "sent" | "discarded";
  created_by: string;
  created_at: string | null;
  sent_at: string | null;
  has_placeholders: boolean;
  in_gmail: boolean;
};

const M = "/api/v1/mail";
const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });

export const mail = {
  status: () => api<MailStatus>(`${M}/status`),
  connect: () => api<{ url: string }>(`${M}/oauth/start`, { method: "POST" }),
  sync: () => api<{ fetched: number; new: number; synced_at: string }>(`${M}/sync`, { method: "POST" }),
  disconnect: () => api<{ disconnected: boolean; revoked_at_google: boolean }>(`${M}/account`, { method: "DELETE" }),
  messages: (filter: { category?: string; priority?: Priority; q?: string } = {}) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(filter)) if (v) p.set(k, v);
    const qs = p.toString();
    return api<{ items: MailMessage[] }>(`${M}/messages${qs ? `?${qs}` : ""}`);
  },
  attention: () => api<Attention>(`${M}/attention`),
  summary: (period: "today" | "yesterday" | "week") =>
    api<Summary>(`${M}/summary`, { method: "POST", ...json({ period }) }),
  search: (q: string) => api<{ items: SearchHit[] }>(`${M}/search?q=${encodeURIComponent(q)}`),
  thread: (id: string) => api<Thread>(`${M}/threads/${encodeURIComponent(id)}`),
  analyse: (id: string) => api<Analysis>(`${M}/threads/${encodeURIComponent(id)}/analysis`, { method: "POST" }),
  draft: (id: string, input: { instructions?: string; body?: string }) =>
    api<Draft>(`${M}/threads/${encodeURIComponent(id)}/draft`, { method: "POST", ...json(input) }),
  drafts: () => api<{ items: Draft[] }>(`${M}/drafts`),
  updateDraft: (id: string, subject: string, body: string) =>
    api<Draft>(`${M}/drafts/${id}`, { method: "PUT", ...json({ subject, body }) }),
  discardDraft: (id: string) => api<void>(`${M}/drafts/${id}`, { method: "DELETE" }),
  send: (id: string) => api<Draft>(`${M}/drafts/${id}/send`, { method: "POST", ...json({ confirm: true }) }),
  followUps: () => api<{ items: FollowUp[] }>(`${M}/follow-ups`),
  setFollowUp: (thread_id: string, due_at: string, note: string) =>
    api<FollowUp>(`${M}/follow-ups`, { method: "POST", ...json({ thread_id, due_at, note }) }),
  doneFollowUp: (id: string) => api<void>(`${M}/follow-ups/${id}/done`, { method: "POST" }),
};

export const CATEGORY_LABEL: Record<string, string> = {
  careers: "Careers",
  academic: "Academic",
  finance: "Finance",
  events: "Events",
  newsletter: "Newsletters",
  promotions: "Promotions",
  social: "Social",
  updates: "Updates",
  personal: "Personal",
  other: "Other",
};

export const PRIORITY_TONE: Record<Priority, "danger" | "neutral" | "accent"> = {
  high: "danger",
  normal: "neutral",
  low: "neutral",
};

/** What the ?gmail= outcome of the Google redirect means, in the owner's words. */
export function connectOutcome(code: string | null): { tone: "success" | "warning"; text: string } | null {
  switch (code) {
    case null:
    case "":
      return null;
    case "connected":
      return { tone: "success", text: "Gmail is connected. JARVIS is reading your recent inbox now." };
    case "denied":
      return { tone: "warning", text: "You cancelled on Google's screen, so nothing was connected." };
    case "scopes":
      return {
        tone: "warning",
        text: "Google did not grant both permissions (read and compose drafts). Connect again and leave both ticked.",
      };
    case "no-refresh":
      return {
        tone: "warning",
        text: "Google did not give JARVIS lasting access. Remove JARVIS at myaccount.google.com → Security → Third-party access, then connect again.",
      };
    case "expired":
      return { tone: "warning", text: "That sign-in link expired or was already used. Press Connect Gmail again." };
    default:
      return { tone: "warning", text: "Connecting to Google failed. Please try again." };
  }
}

/** "Due today", "Due in 3 days", "Overdue"; never a guess when there is no deadline. */
export function dueLabel(daysLeft: number | null): string | null {
  if (daysLeft === null) return null;
  if (daysLeft < 0) return "Deadline passed";
  if (daysLeft === 0) return "Due today";
  if (daysLeft === 1) return "Due tomorrow";
  return `Due in ${daysLeft} days`;
}

/** Why sending is not possible yet, mirroring the API's own refusal (the API decides; this explains). */
export function sendBlocker(d: Pick<Draft, "status" | "to" | "body" | "has_placeholders">): string | null {
  if (d.status !== "draft") return "This draft was already sent or discarded.";
  if (d.to.length === 0) return "The draft has no recipient.";
  if (d.has_placeholders) return "Fill in or remove every [CONFIRM: …] placeholder first.";
  if (!d.body.trim()) return "The draft is empty.";
  return null;
}

/** Split a summary into text and [n] citation parts so citations can link to their sources. */
export function citationParts(text: string): (string | number)[] {
  const out: (string | number)[] = [];
  let last = 0;
  for (const m of text.matchAll(/\[(\d{1,3})\]/g)) {
    if (m.index! > last) out.push(text.slice(last, m.index));
    out.push(Number(m[1]));
    last = m.index! + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
