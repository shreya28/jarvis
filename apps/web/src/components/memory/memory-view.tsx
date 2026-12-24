"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  Brain,
  CalendarDays,
  History,
  Link2,
  ListChecks,
  MessageSquareText,
  Pencil,
  Pin,
  PinOff,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, EmptyState, PageHeader, Panel, Segmented, Skeleton } from "@/components/ui";
import { MemoryControls } from "@/components/memory/memory-controls";
import { ProceduresPanel } from "@/components/memory/procedures-panel";
import { ConnectionsPanel, TimelinePanel } from "@/components/memory/memory-insights";
import { dayLabel, KIND_LABELS, learnedRange, parseEntityNames, type LearnedWindow } from "@/components/memory/memory-utils";

export { dayLabel, KIND_LABELS };
import {
  ApiError,
  memory,
  MEMORY_KINDS,
  type Episode,
  type MemoryDetail,
  type MemoryItem,
  type MemoryKind,
  type MemoryLink,
  type MemoryStats,
} from "@/lib/api";
import { cn } from "@/lib/cn";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

type Tab = "memories" | "timeline" | "connections" | "procedures" | "conversations" | "controls";

export function sourceLabel(item: Pick<MemoryItem, "source">): string {
  if (item.source === "conversation") return "Learned from a conversation";
  if (item.source === "import") return "Imported";
  if (item.source === "agent") return "Saved by an agent";
  return "Added by you";
}

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return v;
}

const inputClass =
  "w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3 py-2 text-sm text-ink placeholder:text-muted " +
  "hover:border-border-strong focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";

function MemoryForm({
  initial,
  onSaved,
  onCancel,
}: {
  initial?: MemoryItem;
  onSaved: (item: MemoryItem) => void;
  onCancel: () => void;
}) {
  const [kind, setKind] = useState<MemoryKind>(initial?.kind ?? "fact");
  const [subject, setSubject] = useState(initial?.subject ?? "");
  const [content, setContent] = useState(initial?.content ?? "");
  const [pinned, setPinned] = useState(initial?.pinned ?? false);
  const [happenedOn, setHappenedOn] = useState(initial?.happened_on ?? "");
  const initialLinks = (initial?.entities ?? []).map((e) => e.name).join(", ");
  const [links, setLinks] = useState(initialLinks);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const entities = parseEntityNames(links, kind, initial?.entities);
      const saved = initial
        ? await memory.update(initial.id, {
            subject,
            content,
            pinned,
            ...(happenedOn ? { happened_on: happenedOn } : { clear_happened_on: !!initial.happened_on }),
            ...(links !== initialLinks ? { entities } : {}),
          })
        : await memory.create({ kind, subject, content, pinned, happened_on: happenedOn || null, entities });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof ApiError ? err : null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" aria-label={initial ? "Edit memory" : "Add a memory"}>
      <div className="grid gap-3 sm:grid-cols-[10rem_1fr]">
        <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink-2">
          Kind
          <select
            value={kind}
            disabled={!!initial}
            onChange={(e) => setKind(e.target.value as MemoryKind)}
            className={cn(inputClass, "h-10")}
          >
            {MEMORY_KINDS.map((k) => (
              <option key={k} value={k}>
                {KIND_LABELS[k]}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink-2">
          About
          <input
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            maxLength={120}
            required
            placeholder="e.g. home city, favourite food, sister"
            className={cn(inputClass, "h-10")}
          />
        </label>
      </div>
      <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink-2">
        What to remember
        <textarea
          value={content}
          onChange={(e) => setContent(e.target.value)}
          maxLength={1000}
          required
          rows={3}
          placeholder="e.g. Lives in Chennai."
          className={inputClass}
        />
      </label>
      <div className="grid gap-3 sm:grid-cols-[10rem_1fr]">
        <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink-2">
          Date (optional)
          <input
            type="date"
            value={happenedOn}
            onChange={(e) => setHappenedOn(e.target.value)}
            className={cn(inputClass, "h-10")}
          />
        </label>
        <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink-2">
          People, projects or places (optional)
          <input
            value={links}
            onChange={(e) => setLinks(e.target.value)}
            maxLength={300}
            placeholder="e.g. Priya, Delhi"
            className={cn(inputClass, "h-10")}
          />
        </label>
      </div>
      <label className="flex items-center gap-2 text-sm text-ink-2">
        <input type="checkbox" checked={pinned} onChange={(e) => setPinned(e.target.checked)} className="size-4 accent-[var(--accent)]" />
        Pin: always give this to JARVIS, not only when it seems relevant
      </label>
      <p className="text-xs text-muted">
        Never store passwords, PINs, OTPs, card or account numbers: JARVIS refuses them.
        {initial && " Changing the text keeps the old version in the history."}
      </p>
      {error && <Alert requestId={error.problem.request_id}>{error.problem.detail}</Alert>}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" loading={busy}>
          {initial ? "Save changes" : "Remember this"}
        </Button>
      </div>
    </form>
  );
}

function HistoryList({ id }: { id: string }) {
  const detail = useAsync<MemoryDetail>(() => memory.get(id), [id]);
  if (detail.status === "loading") return <Skeleton className="h-16" />;
  if (detail.status === "error") return <Alert>{detail.error.problem.detail}</Alert>;
  return (
    <ol className="flex flex-col gap-2 border-l border-border pl-3" aria-label="Version history">
      {detail.data.versions.map((v) => (
        <li key={v.version} className="text-sm">
          <span className="font-mono text-[11px] text-muted">v{v.version}</span>{" "}
          <span className="text-ink">{v.content}</span>
          <span className="block text-[11px] text-muted">
            {v.reason} · <time dateTime={v.created_at} title={absoluteTime(v.created_at)}>{relativeTime(v.created_at)}</time>
          </span>
        </li>
      ))}
    </ol>
  );
}

function MemoryCard({
  item,
  onChanged,
  onDelete,
  onEntity,
}: {
  item: MemoryItem;
  onChanged: (item: MemoryItem) => void;
  onDelete: (item: MemoryItem) => void;
  onEntity: (entity: MemoryLink) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [pinBusy, setPinBusy] = useState(false);

  const togglePin = async () => {
    setPinBusy(true);
    try {
      onChanged(await memory.update(item.id, { pinned: !item.pinned }));
    } finally {
      setPinBusy(false);
    }
  };

  if (editing) {
    return (
      <li className="rounded-[var(--radius-md)] border border-accent/40 bg-surface p-4">
        <MemoryForm
          initial={item}
          onCancel={() => setEditing(false)}
          onSaved={(saved) => {
            setEditing(false);
            onChanged(saved);
          }}
        />
      </li>
    );
  }
  return (
    <li className="group rounded-[var(--radius-md)] border border-border bg-surface/60 p-4" aria-label={`Memory: ${item.subject}`}>
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-ink">{item.subject}</span>
            <Badge>{KIND_LABELS[item.kind]}</Badge>
            {item.pinned && (
              <Badge tone="accent">
                <Pin className="size-3" aria-hidden /> Pinned
              </Badge>
            )}
            {item.happened_on && (
              <Badge>
                <CalendarDays className="size-3" aria-hidden /> {dayLabel(item.happened_on)}
              </Badge>
            )}
            {!item.embedded && <Badge tone="warning">Keyword search only</Badge>}
          </div>
          <p className="mt-1 text-[15px] text-ink-2">{item.content}</p>
          {item.entities.length > 0 && (
            <ul className="mt-2 flex flex-wrap gap-1.5" aria-label="Linked to">
              {item.entities.map((e) => (
                <li key={e.id}>
                  <button
                    type="button"
                    onClick={() => onEntity(e)}
                    className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[12px] text-ink-2 hover:border-accent hover:text-accent"
                    aria-label={`Show memories linked to ${e.name}`}
                  >
                    <Link2 className="size-3" aria-hidden />
                    {e.name}
                    {e.relation && <span className="text-muted">· {e.relation}</span>}
                  </button>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-1.5 text-[11px] text-muted">
            {item.source === "conversation" && item.source_conversation_id ? (
              <Link href={`/conversations/${item.source_conversation_id}`} className="text-accent hover:underline">
                {sourceLabel(item)}
              </Link>
            ) : (
              sourceLabel(item)
            )}
            {" · "}updated <time dateTime={item.updated_at} title={absoluteTime(item.updated_at)}>{relativeTime(item.updated_at)}</time>
            {item.version > 1 && ` · version ${item.version}`}
            {item.use_count > 0 && ` · used in ${item.use_count} ${item.use_count === 1 ? "reply" : "replies"}`}
            {item.reasons.length > 0 && ` · ${item.reasons.join(", ")}`}
          </p>
        </div>
        <div className="flex items-center gap-1">
          <Button variant="ghost" className="h-8 px-2" onClick={() => void togglePin()} loading={pinBusy} aria-label={item.pinned ? `Unpin ${item.subject}` : `Pin ${item.subject}`}>
            {item.pinned ? <PinOff className="size-4" aria-hidden /> : <Pin className="size-4" aria-hidden />}
          </Button>
          <Button variant="ghost" className="h-8 px-2" onClick={() => setEditing(true)} aria-label={`Edit ${item.subject}`}>
            <Pencil className="size-4" aria-hidden />
          </Button>
          {item.version > 1 && (
            <Button
              variant="ghost"
              className="h-8 px-2"
              onClick={() => setShowHistory((s) => !s)}
              aria-expanded={showHistory}
              aria-label={`History of ${item.subject}`}
            >
              <History className="size-4" aria-hidden />
            </Button>
          )}
          <Button variant="ghost" className="h-8 px-2 hover:text-danger" onClick={() => onDelete(item)} aria-label={`Delete ${item.subject}`}>
            <Trash2 className="size-4" aria-hidden />
          </Button>
        </div>
      </div>
      {showHistory && (
        <div className="mt-3">
          <HistoryList id={item.id} />
        </div>
      )}
    </li>
  );
}

function StatsStrip({ stats, onReindex }: { stats: MemoryStats; onReindex: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  return (
    <div className="mb-6 grid gap-3 sm:grid-cols-3">
      <Panel className="p-4">
        <p className="text-xs text-muted">Memories</p>
        <p className="mt-1 text-2xl font-semibold text-ink">{stats.total}</p>
        <p className="text-xs text-muted">
          {stats.by_source.conversation ?? 0} learned · {stats.by_source.manual ?? 0} added · {stats.by_source.import ?? 0} imported
        </p>
      </Panel>
      <Panel className="p-4">
        <p className="text-xs text-muted">Search by meaning</p>
        <p className="mt-1 text-2xl font-semibold text-ink">
          {stats.embedded}/{stats.total}
        </p>
        <div className="flex items-center gap-2 text-xs text-muted">
          {stats.pending_embeddings > 0 ? (
            <>
              <span>{stats.pending_embeddings} waiting for the embedding model</span>
              <button
                type="button"
                className="inline-flex items-center gap-1 text-accent hover:underline disabled:opacity-60"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await onReindex();
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                <RefreshCw className={cn("size-3", busy && "animate-spin")} aria-hidden /> Index now
              </button>
            </>
          ) : (
            <span>Model: {stats.embed_model}</span>
          )}
        </div>
      </Panel>
      <Panel className="p-4">
        <p className="text-xs text-muted">Procedures</p>
        <p className="mt-1 text-2xl font-semibold text-ink">{stats.procedures}</p>
        <p className="text-xs text-muted">Step-by-step ways you like things done</p>
      </Panel>
    </div>
  );
}

function MemoriesPanel({
  onStatsChange,
  entity,
  onEntity,
}: {
  onStatsChange: () => void;
  entity: MemoryLink | null;
  onEntity: (e: MemoryLink | null) => void;
}) {
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<MemoryKind | "all">("all");
  const [learned, setLearned] = useState<LearnedWindow>("any");
  const q = useDebounced(query.trim());
  const list = useAsync(
    () =>
      memory.list({
        q,
        kind: kind === "all" ? null : kind,
        entity: entity?.id ?? null,
        ...learnedRange(learned),
        limit: 200,
      }),
    [q, kind, entity?.id, learned],
  );
  const [notice, setNotice] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [toDelete, setToDelete] = useState<MemoryItem | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [announce, setAnnounce] = useState("");

  const refresh = async () => {
    await list.reload();
    onStatsChange();
  };

  const remove = async () => {
    if (!toDelete) return;
    setDeleting(true);
    try {
      await memory.remove(toDelete.id);
      setAnnounce(`Deleted “${toDelete.subject}”.`);
      setToDelete(null);
      await refresh();
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="relative min-w-[16rem] flex-1">
          <span className="sr-only">Search memories</span>
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" aria-hidden />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search by meaning or keyword…"
            className={cn(inputClass, "h-10 pl-9")}
          />
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-muted">
          Kind
          <select value={kind} onChange={(e) => setKind(e.target.value as MemoryKind | "all")} className={cn(inputClass, "h-10 w-40")}>
            <option value="all">All kinds</option>
            {MEMORY_KINDS.map((k) => (
              <option key={k} value={k}>
                {KIND_LABELS[k]}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-[12px] text-muted">
          Learned
          <select value={learned} onChange={(e) => setLearned(e.target.value as LearnedWindow)} className={cn(inputClass, "h-10 w-40")}>
            <option value="any">Any time</option>
            <option value="week">In the last 7 days</option>
            <option value="month">In the last 30 days</option>
            <option value="year">In the last year</option>
            <option value="older">Over a year ago</option>
          </select>
        </label>
        {!adding && (
          <Button onClick={() => setAdding(true)}>
            <Plus className="size-4" aria-hidden /> Add memory
          </Button>
        )}
      </div>

      {entity && (
        <p className="flex items-center gap-2 text-sm text-ink-2">
          Showing memories linked to <strong className="text-ink">{entity.name}</strong>
          <Button variant="ghost" className="h-7 px-2" onClick={() => onEntity(null)} aria-label={`Stop filtering by ${entity.name}`}>
            <X className="size-4" aria-hidden />
          </Button>
        </p>
      )}
      {notice && (
        <p className="rounded-[var(--radius-md)] border border-border bg-surface/60 px-3.5 py-2.5 text-sm text-ink-2">{notice}</p>
      )}
      {adding && (
        <Panel className="p-4">
          <MemoryForm
            onCancel={() => setAdding(false)}
            onSaved={(item) => {
              setAdding(false);
              const msg =
                item.outcome === "duplicate"
                  ? `Already remembered as “${item.subject}”: nothing new was stored.`
                  : `Remembered “${item.subject}”.`;
              setAnnounce(msg);
              setNotice(item.outcome === "duplicate" ? msg : null);
              void refresh();
            }}
          />
        </Panel>
      )}

      {list.status === "loading" && (
        <div className="flex flex-col gap-2">
          <Skeleton className="h-20" />
          <Skeleton className="h-20" />
        </div>
      )}
      {list.status === "error" && <Alert requestId={list.error.problem.request_id}>{list.error.problem.detail}</Alert>}
      {list.status === "ready" &&
        (list.data.items.length === 0 ? (
          q || kind !== "all" || entity || learned !== "any" ? (
            <EmptyState icon={<Search className="size-6" aria-hidden />} title="No matching memories">
              Nothing matches these filters. Try other words or clear a filter.
            </EmptyState>
          ) : (
            <EmptyState icon={<Brain className="size-6" aria-hidden />} title="JARVIS doesn’t remember anything yet">
              Tell JARVIS about yourself in a conversation (for example “I live in Chennai”) and it will learn, or add a
              memory yourself. Everything stays on your own server.
            </EmptyState>
          )
        ) : (
          <>
            <p className="text-xs text-muted" aria-live="polite">
              {q ? `${list.data.total} relevant` : `${list.data.total} ${list.data.total === 1 ? "memory" : "memories"}`}
            </p>
            <ul className="flex flex-col gap-2">
              {list.data.items.map((item) => (
                <MemoryCard
                  key={item.id}
                  item={item}
                  onDelete={setToDelete}
                  onEntity={onEntity}
                  onChanged={(saved) => {
                    setAnnounce(`Saved “${saved.subject}”.`);
                    void refresh();
                  }}
                />
              ))}
            </ul>
          </>
        ))}

      <div role="status" aria-live="polite" className="sr-only">
        {announce}
      </div>
      {toDelete && (
        <ConfirmDialog
          title="Delete this memory?"
          confirmLabel="Delete permanently"
          busy={deleting}
          onCancel={() => setToDelete(null)}
          onConfirm={() => void remove()}
        >
          “{toDelete.subject}: {toDelete.content}” and all {toDelete.version} of its versions will be erased. This
          cannot be undone.
        </ConfirmDialog>
      )}
    </div>
  );
}

function Highlighted({ text }: { text: string }) {
  // The API marks matches with « »; render them as <mark> without using HTML from the server.
  const parts = text.split(/(«[^»]*»)/g);
  return (
    <>
      {parts.map((p, i) =>
        p.startsWith("«") && p.endsWith("»") ? (
          <mark key={i} className="rounded bg-accent-soft px-0.5 text-ink">
            {p.slice(1, -1)}
          </mark>
        ) : (
          <span key={i}>{p}</span>
        ),
      )}
    </>
  );
}

function ConversationsPanel() {
  const [query, setQuery] = useState("");
  const q = useDebounced(query.trim(), 400);
  const [state, setState] = useState<{ q: string; items: Episode[] | null; error: ApiError | null }>({
    q: "",
    items: null,
    error: null,
  });

  useEffect(() => {
    if (!q) return;
    let cancelled = false;
    memory
      .episodes(q)
      .then((items) => !cancelled && setState({ q, items, error: null }))
      .catch((err) => !cancelled && setState({ q, items: null, error: err instanceof ApiError ? err : null }));
    return () => {
      cancelled = true;
    };
  }, [q]);

  const current = q && state.q === q ? state : null;
  return (
    <div className="flex flex-col gap-4">
      <label className="relative">
        <span className="sr-only">Search past conversations</span>
        <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" aria-hidden />
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search everything you and JARVIS have said…"
          className={cn(inputClass, "h-10 pl-9")}
        />
      </label>
      {!q && (
        <EmptyState icon={<MessageSquareText className="size-6" aria-hidden />} title="Search past conversations">
          Find anything said in any conversation, with a link back to it.
        </EmptyState>
      )}
      {q && !current && <Skeleton className="h-20" />}
      {current?.error && <Alert>{current.error.problem.detail}</Alert>}
      {current?.items &&
        (current.items.length === 0 ? (
          <p className="text-sm text-muted">No messages mention “{q}”.</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {current.items.map((e) => (
              <li key={e.message_id}>
                <Link
                  href={`/conversations/${e.conversation_id}`}
                  className="block rounded-[var(--radius-md)] border border-border bg-surface/60 p-3 hover:border-border-strong"
                >
                  <span className="text-sm font-medium text-ink">{e.conversation_title}</span>
                  <span className="mt-1 block text-sm text-ink-2">
                    <span className="text-muted">{e.role === "user" ? "You: " : "JARVIS: "}</span>
                    <Highlighted text={e.snippet} />
                  </span>
                  <span className="mt-1 block text-[11px] text-muted">{relativeTime(e.created_at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        ))}
    </div>
  );
}

export function MemoryView() {
  const [tab, setTab] = useState<Tab>("memories");
  const [entity, setEntity] = useState<MemoryLink | null>(null);
  const showEntity = (e: MemoryLink | null) => {
    setEntity(e);
    setTab("memories");
  };
  const stats = useAsync(() => memory.stats(), []);

  return (
    <>
      <PageHeader
        title="Memory"
        description="What JARVIS remembers about you. Everything is stored on your own server; you can see where each memory came from, change it, or erase it."
      />
      {stats.status === "ready" && (
        <StatsStrip
          stats={stats.data}
          onReindex={async () => {
            await memory.reindex();
            await stats.reload();
          }}
        />
      )}
      {stats.status === "error" && <Alert requestId={stats.error.problem.request_id}>{stats.error.problem.detail}</Alert>}

      <div className="mb-5 overflow-x-auto">
        <Segmented<Tab>
          label="Memory sections"
          value={tab}
          onChange={setTab}
          options={[
            { value: "memories", label: "Memories" },
            { value: "timeline", label: "Timeline" },
            { value: "connections", label: "Connections" },
            { value: "procedures", label: "Procedures" },
            { value: "conversations", label: "Past conversations" },
            { value: "controls", label: "Controls & backup" },
          ]}
        />
      </div>

      {tab === "memories" && <MemoriesPanel onStatsChange={() => void stats.reload()} entity={entity} onEntity={showEntity} />}
      {tab === "timeline" && <TimelinePanel />}
      {tab === "connections" && <ConnectionsPanel onEntity={showEntity} />}
      {tab === "procedures" && <ProceduresPanel onChange={() => void stats.reload()} icon={<ListChecks className="size-6" aria-hidden />} />}
      {tab === "conversations" && <ConversationsPanel />}
      {tab === "controls" && (
        <MemoryControls onChange={() => void stats.reload()} icon={<ShieldCheck className="size-4" aria-hidden />} />
      )}
    </>
  );
}
