import type { EntityInput, EntityType, MemoryKind, MemoryLink, TimelineEntry } from "@/lib/api";

/**
 * "Priya, Delhi" typed in the form → entity links. Names already linked keep their type and relation;
 * new ones get a type from the memory's kind (a person memory links people, a project memory projects).
 */
export function parseEntityNames(text: string, kind: MemoryKind, existing: MemoryLink[] = []): EntityInput[] {
  const known = new Map(existing.map((e) => [e.name.toLowerCase(), e]));
  const fallback: EntityType = kind === "person" ? "person" : kind === "project" ? "project" : "thing";
  const seen = new Set<string>();
  const out: EntityInput[] = [];
  for (const raw of text.split(",")) {
    const name = raw.trim().replace(/\s+/g, " ");
    const key = name.toLowerCase();
    if (name.length < 2 || seen.has(key)) continue;
    seen.add(key);
    const prior = known.get(key);
    out.push(prior ? { name: prior.name, type: prior.type, relation: prior.relation } : { name, type: fallback });
    if (out.length === 6) break;
  }
  return out;
}

export type LearnedWindow = "any" | "week" | "month" | "year" | "older";

function isoDay(d: Date): string {
  return d.toISOString().slice(0, 10);
}

/** Inclusive date bounds for "when JARVIS learned it". */
export function learnedRange(w: LearnedWindow, today: Date = new Date()): { learnedFrom: string | null; learnedTo: string | null } {
  const daysAgo = (n: number) => isoDay(new Date(today.getTime() - n * 86_400_000));
  switch (w) {
    case "week":
      return { learnedFrom: daysAgo(6), learnedTo: null };
    case "month":
      return { learnedFrom: daysAgo(29), learnedTo: null };
    case "year":
      return { learnedFrom: daysAgo(364), learnedTo: null };
    case "older":
      return { learnedFrom: null, learnedTo: daysAgo(365) };
    default:
      return { learnedFrom: null, learnedTo: null };
  }
}

/** Timeline entries (already newest first) grouped under "December 2026"-style headings. */
export function groupByMonth(entries: TimelineEntry[], locale = "en-IN"): { month: string; entries: TimelineEntry[] }[] {
  const groups: { month: string; entries: TimelineEntry[] }[] = [];
  for (const e of entries) {
    const month = new Date(e.at).toLocaleDateString(locale, { month: "long", year: "numeric", timeZone: "UTC" });
    const last = groups[groups.length - 1];
    if (last && last.month === month) last.entries.push(e);
    else groups.push({ month, entries: [e] });
  }
  return groups;
}

/** Points evenly spaced on a circle, starting at the top, for the connections view. */
export function radialLayout(count: number, radius: number, cx: number, cy: number): { x: number; y: number }[] {
  return Array.from({ length: count }, (_, i) => {
    const a = -Math.PI / 2 + (2 * Math.PI * i) / Math.max(count, 1);
    return { x: Math.round(cx + radius * Math.cos(a)), y: Math.round(cy + radius * Math.sin(a)) };
  });
}

export const ENTITY_LABELS: Record<EntityType, string> = {
  person: "People",
  project: "Projects",
  place: "Places",
  organisation: "Organisations",
  thing: "Other",
};

export const KIND_LABELS: Record<MemoryKind, string> = {
  fact: "Fact",
  preference: "Preference",
  person: "Person",
  project: "Project",
  decision: "Decision",
  goal: "Goal",
  date: "Important date",
  config: "Setup",
  event: "Event",
  other: "Other",
};

export function dayLabel(iso: string): string {
  // Dates (not times) are stored as calendar days: show them without shifting to the local time zone.
  return new Date(`${iso.slice(0, 10)}T00:00:00Z`).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

