import { api, ApiError, bytesToBase64, raw, refreshSession, toProblem } from "@/lib/api";

/**
 * Research and documents (Phase 16, ADR 0017): paper and web search with source attribution, projects,
 * verified quotes, comparison, gaps, citations, reports that keep verified findings apart from AI
 * interpretation, and PDF / DOCX / XLSX / PPTX / Markdown in and out.
 */

export type Verification = {
  verified: boolean;
  how: string;
  service?: string;
  api_url?: string;
  checked_at?: string;
  sha256?: string;
};

export type SearchResult = {
  ref: string;
  provider: string;
  kind: "paper" | "web";
  title: string;
  authors: string[];
  year: number | null;
  venue: string | null;
  doi: string | null;
  url: string | null;
  pdf_url: string | null;
  abstract: string;
  cited_by: number | null;
  open_access: boolean | null;
};

export type SearchResponse = {
  query: string;
  kind: "papers" | "web";
  results: SearchResult[];
  notes: string[];
  errors: Record<string, string>;
};

export type Project = {
  id: string;
  title: string;
  question: string;
  notes: string;
  created_by: string;
  created_at: string | null;
  updated_at: string | null;
  sources?: number;
  findings?: number;
  reports?: number;
};

export type Source = {
  id: string;
  n: number | null;
  kind: string;
  provider: string;
  title: string;
  authors: string[];
  year: number | null;
  venue: string | null;
  doi: string | null;
  url: string | null;
  pdf_url: string | null;
  abstract: string;
  cited_by: number | null;
  open_access: boolean | null;
  verification: Verification;
  analysis: Record<string, unknown> | null;
  notes: string;
  has_full_text: boolean;
  full_text_chars: number;
  fetched_at: string | null;
  added_by: string;
  created?: boolean;
};

export type Finding = {
  id: string;
  source_id: string;
  source_n: number | null;
  quote: string;
  location: string;
  note: string;
  verified: boolean;
  created_by: string;
  created_at: string | null;
};

export type Checks = {
  cited?: number[];
  uncited_sources?: number[];
  removed_citations?: number[];
  quotes_verified?: number;
  quotes_not_found?: number;
  sentences_without_citation?: number;
};

export type ReportKind = "summary" | "literature_review" | "comparison" | "gaps" | "report";

export type Report = {
  id: string;
  project_id: string | null;
  kind: ReportKind | "document";
  kind_label: string;
  title: string;
  generated_by: "owner" | "rules" | "model";
  model: string | null;
  checks: Checks;
  created_by: string;
  created_at: string | null;
  updated_at: string | null;
  body?: string;
};

export type ProjectDetail = Project & { source_list: Source[]; finding_list: Finding[]; report_list: Report[] };

export type CompareRow = {
  n: number;
  id: string;
  title: string;
  year: number | null;
  venue: string | null;
  provider: string;
  kind: string;
  peer_reviewed: boolean | null;
  cited_by: number | null;
  open_access: boolean | null;
  full_text: boolean;
  words: number | null;
  findings: number;
  key_terms: string[];
  verified_source: boolean;
};

export type Comparison = {
  rows: CompareRow[];
  years: { from: number | null; to: number | null };
  terms_in_every_source: string[];
  terms_in_several_sources: string[];
  table_markdown: string;
  note: string;
};

export type Gaps = {
  stated_by_sources: { source_n: number; source_id: string; quote: string; location: string }[];
  observations: string[];
  note: string;
};

export type Analysis = {
  kind: string;
  title: string | null;
  notes: string[];
  doi_in_text: string | null;
  stats: {
    pages: number | null;
    words: number;
    sentences: number;
    reading_minutes: number;
    sections_found: string[];
    references_found: number;
    frequent_terms: { term: string; count: number }[];
  };
  preview: string;
};

export type Overview = {
  projects: number;
  sources: number;
  reports: number;
  web_search: "brave" | "wikipedia";
  openalex_key: boolean;
  contact_set: boolean;
  formats: ExportFormat[];
  readable: string[];
};

export type ExportFormat = "md" | "docx" | "xlsx" | "pptx" | "pdf" | "html";
export type CiteStyle = "apa" | "ieee" | "bibtex";

export const ERASE_PHRASE = "ERASE RESEARCH DATA";
export const READABLE = ".pdf,.docx,.xlsx,.pptx,.md,.txt,.html,.htm";
export const MAX_FILE_BYTES = 20 * 1024 * 1024;

const R = "/api/v1/research";
const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });

export const research = {
  overview: () => api<Overview>(`${R}/overview`),
  search: (query: string, kind: "papers" | "web", providers?: string[]) =>
    api<SearchResponse>(`${R}/search`, { method: "POST", ...json({ query, kind, providers: providers?.length ? providers : null }) }),
  projects: () => api<Project[]>(`${R}/projects`),
  createProject: (title: string, question: string) =>
    api<Project>(`${R}/projects`, { method: "POST", ...json({ title, question }) }),
  project: (id: string) => api<ProjectDetail>(`${R}/projects/${id}`),
  updateProject: (id: string, body: Partial<Pick<Project, "title" | "question" | "notes">>) =>
    api<Project>(`${R}/projects/${id}`, { method: "PATCH", ...json(body) }),
  deleteProject: (id: string) => api<void>(`${R}/projects/${id}`, { method: "DELETE" }),
  addSource: (
    projectId: string,
    body: { ref?: string; doi?: string; url?: string; title?: string; authors?: string[]; year?: number | null; venue?: string; abstract?: string },
  ) => api<Source>(`${R}/projects/${projectId}/sources`, { method: "POST", ...json(body) }),
  async addFile(projectId: string, file: File): Promise<Source> {
    const content_base64 = await bytesToBase64(await file.arrayBuffer());
    return api<Source>(`${R}/projects/${projectId}/files`, { method: "POST", ...json({ filename: file.name, content_base64 }) });
  },
  async analyze(file: File): Promise<Analysis> {
    const content_base64 = await bytesToBase64(await file.arrayBuffer());
    return api<Analysis>(`${R}/analyze`, { method: "POST", ...json({ filename: file.name, content_base64 }) });
  },
  fetchSource: (id: string) => api<Source>(`${R}/sources/${id}/fetch`, { method: "POST" }),
  removeSource: (id: string) => api<void>(`${R}/sources/${id}`, { method: "DELETE" }),
  addFinding: (source_id: string, quote: string, note: string) =>
    api<Finding>(`${R}/findings`, { method: "POST", ...json({ source_id, quote, note }) }),
  removeFinding: (id: string) => api<void>(`${R}/findings/${id}`, { method: "DELETE" }),
  compare: (id: string) => api<Comparison>(`${R}/projects/${id}/compare`),
  gaps: (id: string) => api<Gaps>(`${R}/projects/${id}/gaps`),
  bibliography: (id: string, style: CiteStyle) =>
    api<{ style: CiteStyle; text: string }>(`${R}/projects/${id}/bibliography?style=${style}`),
  generate: (id: string, kind: ReportKind, instructions = "") =>
    api<Report>(`${R}/projects/${id}/reports`, { method: "POST", ...json({ kind, instructions }) }),
  reports: () => api<Report[]>(`${R}/reports`),
  report: (id: string) => api<Report>(`${R}/reports/${id}`),
  saveDocument: (title: string, body: string, project_id?: string | null) =>
    api<Report>(`${R}/documents`, { method: "POST", ...json({ title, body, project_id: project_id ?? null }) }),
  updateDocument: (id: string, title: string, body: string) =>
    api<Report>(`${R}/reports/${id}`, { method: "PUT", ...json({ title, body }) }),
  removeReport: (id: string) => api<void>(`${R}/reports/${id}`, { method: "DELETE" }),
  /** The exported file and its suggested name. */
  async export(id: string, format: ExportFormat): Promise<{ blob: Blob; filename: string }> {
    const path = `${R}/reports/${id}/export?format=${format}`;
    let res = await raw(path);
    if (res.status === 401 && (await refreshSession())) res = await raw(path);
    if (!res.ok) throw new ApiError(await toProblem(res));
    const match = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "");
    return { blob: await res.blob(), filename: match?.[1] ?? `report.${format}` };
  },
  erase: () => api<Record<string, number>>(`${R}/erase`, { method: "POST", ...json({ confirm: ERASE_PHRASE }) }),
};

export const PROVIDER_LABEL: Record<string, string> = {
  openalex: "OpenAlex",
  crossref: "Crossref",
  arxiv: "arXiv",
  brave: "Brave Search",
  wikipedia: "Wikipedia",
  web: "Web page",
  owner: "Typed by you",
  file: "Your file",
};

export const FORMAT_LABEL: Record<ExportFormat, string> = {
  md: "Markdown",
  docx: "Word (DOCX)",
  xlsx: "Excel (XLSX)",
  pptx: "PowerPoint (PPTX)",
  pdf: "PDF",
  html: "HTML",
};

export const KIND_OPTIONS: { value: ReportKind; label: string }[] = [
  { value: "summary", label: "Summary" },
  { value: "literature_review", label: "Literature review" },
  { value: "comparison", label: "Comparison" },
  { value: "gaps", label: "Research gaps" },
  { value: "report", label: "Report" },
];

/** Who wrote a report, in the owner's words: the label that keeps verified text apart from interpretation. */
export function authorship(r: Pick<Report, "generated_by" | "model" | "created_by">): {
  tone: "success" | "accent" | "neutral";
  label: string;
  hint: string;
} {
  if (r.generated_by === "model") {
    return {
      tone: "accent",
      label: `AI interpretation${r.model ? ` · ${r.model}` : ""}`,
      hint: "Written by a model from your sources. Citations and quotes were checked; the reasoning was not.",
    };
  }
  if (r.generated_by === "rules") {
    return { tone: "success", label: "Extracted, no model", hint: "Quoted and counted from your sources; nothing was interpreted." };
  }
  return { tone: "neutral", label: r.created_by === "owner" ? "Written by you" : "Written by an agent", hint: "Citations were checked against the project's sources." };
}

/** One line on what the citation check found, or null when there is nothing to report. */
export function checkSummary(c: Checks | null | undefined): string | null {
  if (!c) return null;
  const parts: string[] = [];
  if (c.cited?.length) parts.push(`cites ${c.cited.length} source(s)`);
  if (c.quotes_verified) parts.push(`${c.quotes_verified} quote(s) found word for word`);
  if (c.quotes_not_found) parts.push(`${c.quotes_not_found} quote(s) not found in their source`);
  if (c.removed_citations?.length) parts.push(`removed citation(s) to missing source(s): ${c.removed_citations.map((n) => `[${n}]`).join(" ")}`);
  if (c.sentences_without_citation) parts.push(`${c.sentences_without_citation} sentence(s) without a citation`);
  return parts.length ? parts.join(" · ") : null;
}

/** "A. Iyer, K. Raman and 3 more" with no invented names. */
export function authorLine(authors: string[], max = 3): string {
  if (!authors.length) return "Authors not given";
  if (authors.length <= max) return authors.join(", ");
  return `${authors.slice(0, max).join(", ")} and ${authors.length - max} more`;
}

/** Why a file cannot be sent, before it is read; the API decides, this explains. */
export function fileProblem(file: Pick<File, "name" | "size">): string | null {
  const ext = file.name.toLowerCase().split(".").pop() ?? "";
  if (!["pdf", "docx", "xlsx", "pptx", "md", "markdown", "txt", "html", "htm"].includes(ext)) {
    return "JARVIS reads PDF, DOCX, XLSX, PPTX, Markdown, text and HTML files.";
  }
  if (file.size > MAX_FILE_BYTES) return "Files can be up to 20 MB.";
  if (file.size === 0) return "That file is empty.";
  return null;
}
