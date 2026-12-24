"use client";

import { useState } from "react";
import { CalendarDays, GitBranch, Pencil, Plus, Share2 } from "lucide-react";
import { Alert, Badge, Button, EmptyState, Skeleton } from "@/components/ui";
import { dayLabel, ENTITY_LABELS, groupByMonth, KIND_LABELS, radialLayout } from "@/components/memory/memory-utils";
import { ApiError, memory, type EntityType, type MemoryEntity, type MemoryGraph, type MemoryLink, type TimelineEntry } from "@/lib/api";
import { absoluteTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

const EVENT_LABELS: Record<TimelineEntry["event"], string> = {
  added: "Learned",
  changed: "Changed",
  happened: "Date",
};

function EventIcon({ event }: { event: TimelineEntry["event"] }) {
  const cls = "size-3.5";
  if (event === "changed") return <Pencil className={cls} aria-hidden />;
  if (event === "happened") return <CalendarDays className={cls} aria-hidden />;
  return <Plus className={cls} aria-hidden />;
}

export function TimelinePanel() {
  const first = useAsync(() => memory.timeline(), []);
  const [more, setMore] = useState<TimelineEntry[]>([]);
  const [next, setNext] = useState<string | null | undefined>(undefined);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  if (first.status === "loading") return <Skeleton className="h-40" />;
  if (first.status === "error") return <Alert requestId={first.error.problem.request_id}>{first.error.problem.detail}</Alert>;

  const entries = [...first.data.entries, ...more];
  const cursor = next === undefined ? first.data.next_before : next;
  if (entries.length === 0) {
    return (
      <EmptyState icon={<GitBranch className="size-6" aria-hidden />} title="Nothing on the timeline yet">
        When JARVIS learns something, or you change a memory, it appears here in order. Memories with a date (a birthday,
        a deadline) also appear on that date.
      </EmptyState>
    );
  }

  const loadOlder = async () => {
    if (!cursor) return;
    setLoading(true);
    setError(null);
    try {
      const page = await memory.timeline(cursor);
      setMore((m) => [...m, ...page.entries]);
      setNext(page.next_before);
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex flex-col gap-6">
      <p className="text-sm text-muted">
        When each memory was learned or changed, newest first. Dated memories (birthdays, deadlines, decisions) are placed on
        their own date.
      </p>
      {groupByMonth(entries).map((g) => (
        <section key={g.month} aria-label={g.month}>
          <h3 className="mb-2 text-[13px] font-semibold text-ink-2">{g.month}</h3>
          <ol className="flex flex-col gap-2 border-l border-border pl-4">
            {g.entries.map((e, i) => (
              <li key={`${e.item_id}-${e.event}-${e.version}-${i}`} className="relative text-sm">
                <span className="absolute top-1 -left-[1.4rem] flex size-5 items-center justify-center rounded-full border border-border bg-bg-elevated text-muted">
                  <EventIcon event={e.event} />
                </span>
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-ink">{e.subject}</span>
                  <Badge>{EVENT_LABELS[e.event]}</Badge>
                  <Badge>{KIND_LABELS[e.kind]}</Badge>
                </span>
                <span className="mt-0.5 block text-ink-2">{e.content}</span>
                <span className="block text-[11px] text-muted">
                  {e.event === "happened" ? (
                    <time dateTime={e.at.slice(0, 10)}>{dayLabel(e.at)}</time>
                  ) : (
                    <time dateTime={e.at}>{absoluteTime(e.at)}</time>
                  )}
                  {e.event === "changed" && ` · version ${e.version}`}
                  {e.reason && e.event !== "happened" && ` · ${e.reason}`}
                </span>
              </li>
            ))}
          </ol>
        </section>
      ))}
      {error && <Alert>{error.problem.detail}</Alert>}
      {cursor && (
        <Button variant="outline" onClick={() => void loadOlder()} loading={loading} className="self-start">
          Show older
        </Button>
      )}
    </div>
  );
}

const TYPE_COLOR: Record<EntityType, string> = {
  person: "var(--accent)",
  project: "var(--success, #3fb68b)",
  place: "var(--warning, #d9a441)",
  organisation: "var(--info, #6aa3ff)",
  thing: "var(--muted)",
};
const MAX_NODES = 24;

function toLink(e: MemoryEntity, relation = ""): MemoryLink {
  return { id: e.id, name: e.name, type: e.type, relation };
}

function GraphPicture({ graph, onPick }: { graph: MemoryGraph; onPick: (e: MemoryEntity) => void }) {
  const nodes = graph.nodes.slice(0, MAX_NODES);
  const size = 520;
  const c = size / 2;
  const points = radialLayout(nodes.length, nodes.length > 12 ? 205 : 170, c, c);
  const pos = new Map(nodes.map((n, i) => [n.id, points[i]]));
  pos.set("you", { x: c, y: c });
  const summary = `${graph.nodes.length} people, projects, places and things linked to your memories.`;
  return (
    <svg viewBox={`0 0 ${size} ${size}`} className="mx-auto w-full max-w-[520px]" role="img" aria-label={summary}>
      {graph.edges.map((e, i) => {
        const a = pos.get(e.source);
        const b = pos.get(e.target);
        if (!a || !b) return null;
        const fromYou = e.source === "you";
        return (
          <g key={i}>
            <line
              x1={a.x}
              y1={a.y}
              x2={b.x}
              y2={b.y}
              stroke="var(--border-strong)"
              strokeWidth={fromYou ? 1.25 : 1}
              strokeDasharray={fromYou ? undefined : "4 4"}
            />
            {fromYou && (
              <text x={(a.x + b.x) / 2} y={(a.y + b.y) / 2 - 4} textAnchor="middle" fontSize="10" fill="var(--muted)">
                {e.label.length > 18 ? `${e.label.slice(0, 17)}…` : e.label}
              </text>
            )}
          </g>
        );
      })}
      <circle cx={c} cy={c} r={26} fill="var(--surface-2)" stroke="var(--accent)" strokeWidth={1.5} />
      <text x={c} y={c + 4} textAnchor="middle" fontSize="12" fontWeight={600} fill="var(--ink)">
        You
      </text>
      {nodes.map((n) => {
        const p = pos.get(n.id)!;
        return (
          <g key={n.id} onClick={() => onPick(n)} className="cursor-pointer" aria-hidden>
            <circle cx={p.x} cy={p.y} r={8 + Math.min(n.memories, 6) * 1.5} fill={TYPE_COLOR[n.type]} opacity={0.9} />
            <text x={p.x} y={p.y + 24} textAnchor="middle" fontSize="11" fill="var(--ink-2)">
              {n.name.length > 16 ? `${n.name.slice(0, 15)}…` : n.name}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function ConnectionsPanel({ onEntity }: { onEntity: (e: MemoryLink) => void }) {
  const graph = useAsync(() => memory.graph(), []);
  if (graph.status === "loading") return <Skeleton className="h-64" />;
  if (graph.status === "error") return <Alert requestId={graph.error.problem.request_id}>{graph.error.problem.detail}</Alert>;
  const g = graph.data;
  if (g.nodes.length === 0) {
    return (
      <EmptyState icon={<Share2 className="size-6" aria-hidden />} title="No connections yet">
        When a memory mentions a person, project or place (for example “My sister Priya lives in Delhi”), JARVIS links them
        here so you can see everything about each one.
      </EmptyState>
    );
  }
  const relationTo = new Map(g.edges.filter((e) => e.source === "you").map((e) => [e.target, e.label]));
  const groups = (Object.keys(ENTITY_LABELS) as EntityType[])
    .map((t) => ({ type: t, items: g.nodes.filter((n) => n.type === t) }))
    .filter((x) => x.items.length > 0);
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
      <div>
        <GraphPicture graph={g} onPick={(n) => onEntity(toLink(n, relationTo.get(n.id)))} />
        {g.nodes.length > MAX_NODES && (
          <p className="text-center text-xs text-muted">Showing the {MAX_NODES} most connected; all are listed alongside.</p>
        )}
        <p className="mt-2 text-center text-xs text-muted">
          Solid lines: how each one relates to you. Dashed: mentioned in the same memory.
        </p>
      </div>
      <div className="flex flex-col gap-4">
        {groups.map((grp) => (
          <section key={grp.type} aria-label={ENTITY_LABELS[grp.type]}>
            <h3 className="mb-1.5 flex items-center gap-2 text-[13px] font-semibold text-ink-2">
              <span className="inline-block size-2.5 rounded-full" style={{ background: TYPE_COLOR[grp.type] }} aria-hidden />
              {ENTITY_LABELS[grp.type]}
            </h3>
            <ul className="flex flex-col gap-1">
              {grp.items.map((n) => (
                <li key={n.id}>
                  <button
                    type="button"
                    onClick={() => onEntity(toLink(n, relationTo.get(n.id)))}
                    className="flex w-full items-baseline justify-between gap-2 rounded-[var(--radius-sm)] px-2 py-1 text-left text-sm hover:bg-surface-2"
                  >
                    <span className="truncate text-ink">
                      {n.name}
                      {relationTo.get(n.id) && <span className="text-muted"> · {relationTo.get(n.id)}</span>}
                    </span>
                    <span className="shrink-0 text-xs text-muted">
                      {n.memories}
                      <span className="sr-only">{n.memories === 1 ? " memory" : " memories"}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
