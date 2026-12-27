import { api, bytesToBase64 } from "@/lib/api";
import type { BadgeTone } from "@/components/ui";

/**
 * Career (Phase 15, ADR 0016): company job boards (Greenhouse, Lever, Ashby), your LinkedIn data export,
 * matching, the application tracker and documents. A field the posting does not state is null and is shown
 * as "not given", never estimated. JARVIS never submits applications or contacts anyone.
 */

export const NOT_GIVEN = "not given";
export const ERASE_PHRASE = "ERASE CAREER DATA";

export type Position = { company: string; title: string; description: string; location: string; start: string; end: string };
export type Education = { school: string; degree: string; start: string; end: string; notes: string };
export type Certification = { name: string; authority: string; start: string };
export type ProfileData = {
  name: string;
  headline: string;
  summary: string;
  location: string;
  positions: Position[];
  education: Education[];
  skills: string[];
  certifications: Certification[];
};
export type WorkMode = "remote" | "hybrid" | "onsite";
export type Preferences = {
  roles: string[];
  locations: string[];
  work_modes: WorkMode[];
  internships_only: boolean;
  min_stipend: number | null;
};
export type Suggestion = { level: "high" | "medium" | "low"; text: string; why: string };
export type Profile = {
  data: ProfileData;
  preferences: Preferences;
  source: string | null;
  imported_at: string | null;
  review: Suggestion[];
  experience_years: number;
  graduation_year: number | null;
  empty: boolean;
  found?: string[];
};

export type Stipend = {
  min?: number;
  max?: number | null;
  currency?: string | null;
  period?: "month" | "year" | "week" | "hour" | null;
  text?: string | null;
  unpaid?: boolean;
  from?: "board" | "description";
};
export type Verification = {
  verified: boolean;
  how: string;
  provider?: string;
  board?: string;
  api_url?: string;
  checked_at?: string;
  note?: string;
};
export type Eligibility = { state: "meets" | "check" | "may not meet"; reasons: string[]; problems: string[] };
export type Match = {
  score: number;
  have: string[];
  missing: string[];
  eligibility: Eligibility;
  reasons: string[];
  paid: boolean;
  monthly_inr: number | null;
};
export type Opportunity = {
  id: string;
  company: string;
  title: string;
  location: string | null;
  work_mode: WorkMode | null;
  employment_type: string | null;
  duration: string | null;
  stipend: Stipend | null;
  eligibility: string[];
  skills: string[];
  deadline: string | null;
  link: string | null;
  verification: Verification;
  is_internship: boolean;
  status: "open" | "closed";
  posted_at: string | null;
  fetched_at: string | null;
  manual: boolean;
  description?: string;
  match?: Match;
  application?: Application | null;
};
export type Recommendations = {
  items: Opportunity[];
  total: number;
  internships_only: boolean;
  profile_empty: boolean;
  ranking: string;
};
export type Source = {
  id: string;
  provider: "greenhouse" | "lever" | "ashby";
  board: string;
  company: string;
  last_fetched_at: string | null;
  last_count: number | null;
  last_error: string | null;
};
export const STAGES = ["discover", "research", "match", "prepare", "review", "approve", "submit", "track"] as const;
export type Stage = (typeof STAGES)[number];
export const OUTCOMES = ["interviewing", "offer", "rejected", "withdrawn", "no_response"] as const;
export type Outcome = (typeof OUTCOMES)[number];
export type Application = {
  id: string;
  opportunity_id: string;
  stage: Stage;
  outcome: Outcome | null;
  notes: string;
  next_action: string | null;
  next_action_on: string | null;
  submitted_at: string | null;
  history: { stage: Stage; at: string; by: string; note: string | null }[];
  created_by: string;
  updated_at: string | null;
  opportunity?: Opportunity;
};
export type DocKind = "resume" | "cover_letter" | "hr_message" | "interview_prep" | "note";
export type CareerDocument = {
  id: string;
  opportunity_id: string | null;
  kind: DocKind;
  title: string;
  body: string;
  notes: string[];
  created_by: string;
  updated_at: string | null;
  warnings?: string[];
};
export type Analysis = Omit<Opportunity, "id" | "verification" | "status" | "manual" | "fetched_at" | "posted_at"> & {
  years_required: number | null;
  degrees: string[];
};
export type Research = {
  company: string;
  open_roles: number;
  internships: number;
  locations: string[];
  work_modes: string[];
  summary: { name: string; description: string | null; summary: string; url: string | null; source: string } | null;
  summary_note: string | null;
  sources: string[];
};
export type Overview = {
  profile_empty: boolean;
  profile_source: string | null;
  sources: number;
  open_roles: number;
  stages: Record<Stage, number>;
  deadlines: { id: string; title: string; company: string; deadline: string }[];
};

// ------------------------------------------------------------------------------------------ helpers

const CURRENCY: Record<string, string> = { INR: "₹", USD: "$", EUR: "€", GBP: "£" };
const PER: Record<string, string> = { month: "a month", year: "a year", week: "a week", hour: "an hour" };

/** Indian digit grouping (1,00,000). */
export function grouped(n: number): string {
  return Math.round(n).toLocaleString("en-IN");
}

/** The stipend exactly as stated, or "unpaid", or "not given". */
export function stipendText(s: Stipend | null | undefined): string {
  if (!s) return NOT_GIVEN;
  if (s.unpaid) return "Unpaid";
  if (!s.min) return s.text || NOT_GIVEN;
  const sym = s.currency ? (CURRENCY[s.currency] ?? `${s.currency} `) : "";
  const range = s.max && s.max !== s.min ? `${sym}${grouped(s.min)}–${sym}${grouped(s.max)}` : `${sym}${grouped(s.min)}`;
  return s.period ? `${range} ${PER[s.period]}` : `${range} (period not given)`;
}

export function workModeText(m: WorkMode | null | undefined): string {
  return m === "onsite" ? "On-site" : m === "remote" ? "Remote" : m === "hybrid" ? "Hybrid" : NOT_GIVEN;
}

export function given(v: string | null | undefined): string {
  return v && v.trim() ? v : NOT_GIVEN;
}

export function deadlineText(d: string | null, today: Date = new Date()): string {
  if (!d) return NOT_GIVEN;
  const day = new Date(`${d}T00:00:00`);
  const days = Math.ceil((day.getTime() - new Date(today.toDateString()).getTime()) / 86_400_000);
  const label = day.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  if (days < 0) return `${label} (passed)`;
  if (days === 0) return `${label} (today)`;
  return days <= 14 ? `${label} (${days} day${days === 1 ? "" : "s"} left)` : label;
}

export function eligibilityTone(e: Eligibility | undefined): BadgeTone {
  return e?.state === "meets" ? "success" : e?.state === "may not meet" ? "danger" : "warning";
}

export function scoreTone(score: number): BadgeTone {
  return score >= 70 ? "success" : score >= 45 ? "accent" : "neutral";
}

export function verifiedText(v: Verification): string {
  return v.verified ? `Verified: ${v.how}` : `Not verified: ${v.note ?? v.how}`;
}

const STAGE_LABEL: Record<Stage, string> = {
  discover: "Discover",
  research: "Research",
  match: "Match",
  prepare: "Prepare",
  review: "Review",
  approve: "Approved",
  submit: "Submitted",
  track: "Tracking",
};
export function stageLabel(s: Stage): string {
  return STAGE_LABEL[s];
}

export function outcomeLabel(o: Outcome): string {
  return o === "no_response" ? "No response" : o[0].toUpperCase() + o.slice(1);
}

/** The next stages the owner may choose from here (approve before submit; track after submit). */
export function nextStages(a: Pick<Application, "stage" | "submitted_at">): Stage[] {
  const i = STAGES.indexOf(a.stage);
  return STAGES.filter((s, j) => {
    if (j === i) return false;
    if (s === "submit") return a.stage === "approve";
    if (s === "track") return a.submitted_at !== null;
    return true;
  });
}

export const DOC_LABEL: Record<DocKind, string> = {
  resume: "Tailored resume",
  cover_letter: "Cover letter",
  hr_message: "Recruiter message",
  interview_prep: "Interview preparation",
  note: "Note",
};

/** Split comma or newline separated text into clean, unique items. */
export function splitList(text: string): string[] {
  const out: string[] = [];
  for (const part of text.split(/[,\n]/)) {
    const v = part.trim();
    if (v && !out.some((o) => o.toLowerCase() === v.toLowerCase())) out.push(v);
  }
  return out;
}

// ------------------------------------------------------------------------------------------ client

const C = "/api/v1/career";
const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });
const q = (params: Record<string, string | undefined>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const career = {
  overview: () => api<Overview>(`${C}/overview`),
  profile: () => api<Profile>(`${C}/profile`),
  saveProfile: (body: { data?: ProfileData; preferences?: Preferences }) =>
    api<Profile>(`${C}/profile`, { method: "PUT", ...json(body) }),
  importArchive: async (file: File) =>
    api<Profile>(`${C}/profile/import`, {
      method: "POST",
      ...json({ filename: file.name, content_base64: await bytesToBase64(await file.arrayBuffer()) }),
    }),
  sources: () => api<Source[]>(`${C}/sources`),
  follow: (board: string, provider?: Source["provider"], company?: string) =>
    api<{ source: Source; open: number; new: number; closed: number }>(`${C}/sources`, {
      method: "POST",
      ...json({ board, provider: provider ?? null, company: company || null }),
    }),
  refresh: (id: string) => api<{ source: Source; open: number; new: number; closed: number }>(`${C}/sources/${id}/refresh`, { method: "POST" }),
  refreshAll: () => api<{ refreshed: unknown[]; failed: { id: string; error: string }[] }>(`${C}/sources/refresh`, { method: "POST" }),
  unfollow: (id: string) => api<void>(`${C}/sources/${id}`, { method: "DELETE" }),
  opportunities: (params: { q?: string; internships?: boolean } = {}) =>
    api<Recommendations>(
      `${C}/opportunities${q({ q: params.q, internships: params.internships === undefined ? undefined : String(params.internships) })}`,
    ),
  opportunity: (id: string) => api<Opportunity>(`${C}/opportunities/${id}`),
  addOpportunity: (body: { company: string; title: string; location?: string; link?: string; description?: string }) =>
    api<Opportunity>(`${C}/opportunities`, { method: "POST", ...json(body) }),
  removeOpportunity: (id: string) => api<void>(`${C}/opportunities/${id}`, { method: "DELETE" }),
  analyze: (text: string, title = "") => api<Analysis & { match: Match }>(`${C}/analyze`, { method: "POST", ...json({ text, title }) }),
  research: (company: string) => api<Research>(`${C}/research${q({ company })}`),
  applications: () => api<Application[]>(`${C}/applications`),
  track: (oppId: string) => api<Application>(`${C}/opportunities/${oppId}/track`, { method: "POST" }),
  updateApplication: (
    id: string,
    body: { stage?: Stage; outcome?: Outcome; notes?: string; next_action?: string; next_action_on?: string; clear_next?: boolean },
  ) => api<Application>(`${C}/applications/${id}`, { method: "PATCH", ...json(body) }),
  removeApplication: (id: string) => api<void>(`${C}/applications/${id}`, { method: "DELETE" }),
  documents: (oppId?: string) => api<CareerDocument[]>(`${C}/documents${q({ opportunity_id: oppId })}`),
  generate: (oppId: string, kind: Exclude<DocKind, "note">) =>
    api<CareerDocument>(`${C}/opportunities/${oppId}/documents`, { method: "POST", ...json({ kind }) }),
  saveDocument: (doc: Pick<CareerDocument, "id" | "kind" | "title" | "body" | "opportunity_id">) =>
    api<CareerDocument>(`${C}/documents/${doc.id}`, {
      method: "PUT",
      ...json({ kind: doc.kind, title: doc.title, body: doc.body, opportunity_id: doc.opportunity_id }),
    }),
  removeDocument: (id: string) => api<void>(`${C}/documents/${id}`, { method: "DELETE" }),
  erase: () => api<Record<string, number>>(`${C}/erase`, { method: "POST", ...json({ confirm: ERASE_PHRASE }) }),
};
