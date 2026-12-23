"use client";

import { useEffect, useState } from "react";
import { Activity as ActivityIcon } from "lucide-react";
import { Alert, Badge, Button, EmptyState, PageHeader, Segmented, Skeleton } from "@/components/ui";
import { activity, ApiError, type ActivityItem } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";

type Category = "all" | "security" | "settings";
const PAGE = 50;

function dayLabel(iso: string): string {
  const d = new Date(iso);
  const today = new Date();
  const y = new Date();
  y.setDate(today.getDate() - 1);
  if (d.toDateString() === today.toDateString()) return "Today";
  if (d.toDateString() === y.toDateString()) return "Yesterday";
  return new Intl.DateTimeFormat("en-IN", { dateStyle: "full" }).format(d);
}

export default function ActivityPage() {
  const [category, setCategory] = useState<Category>("all");
  const [items, setItems] = useState<ActivityItem[] | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);

  useEffect(() => {
    let cancelled = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reset when the filter changes
    setItems(null);
    setError(null);
    activity
      .list({ limit: PAGE, category: category === "all" ? null : category })
      .then((p) => {
        if (cancelled) return;
        setItems(p.items);
        setNext(p.next_before);
      })
      .catch((e: unknown) => !cancelled && setError(e instanceof ApiError ? e : null));
    return () => {
      cancelled = true;
    };
  }, [category]);

  const loadMore = async () => {
    if (next === null) return;
    setLoadingMore(true);
    try {
      const p = await activity.list({ limit: PAGE, before: next, category: category === "all" ? null : category });
      setItems((prev) => [...(prev ?? []), ...p.items]);
      setNext(p.next_before);
    } catch (e) {
      setError(e instanceof ApiError ? e : null);
    } finally {
      setLoadingMore(false);
    }
  };

  const groups: [string, ActivityItem[]][] = [];
  for (const it of items ?? []) {
    const label = dayLabel(it.created_at);
    const last = groups.at(-1);
    if (last && last[0] === label) last[1].push(it);
    else groups.push([label, [it]]);
  }

  return (
    <>
      <PageHeader
        title="Activity"
        description="A record of what happened in your JARVIS, newest first. Written by the server as events occur."
      />
      <div className="mb-6">
        <Segmented
          label="Filter by category"
          value={category}
          onChange={setCategory}
          options={[
            { value: "all", label: "All" },
            { value: "security", label: "Security" },
            { value: "settings", label: "Settings" },
          ]}
        />
      </div>

      {error && <Alert requestId={error.requestId}>{error.message}</Alert>}
      {!error && items === null && (
        <div className="space-y-2">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-12" />
          ))}
        </div>
      )}
      {items && items.length === 0 && (
        <EmptyState icon={<ActivityIcon className="size-6" />} title="No activity in this category" />
      )}
      {items && items.length > 0 && (
        <div className="space-y-8">
          {groups.map(([label, group]) => (
            <section key={label} aria-labelledby={`day-${label}`}>
              <h2 id={`day-${label}`} className="mb-3 text-xs font-semibold tracking-wider text-muted uppercase">
                {label}
              </h2>
              <ol className="relative space-y-1 border-l border-border pl-5">
                {group.map((a) => (
                  <li key={a.id} className="relative rounded-[var(--radius-md)] px-3 py-2.5 hover:bg-surface-hover">
                    <span
                      aria-hidden
                      className={
                        a.action.includes("failed") || a.action.includes("reuse")
                          ? "absolute top-4 -left-[25px] size-2 rounded-full bg-warning"
                          : "absolute top-4 -left-[25px] size-2 rounded-full bg-accent"
                      }
                    />
                    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                      <p className="text-sm text-ink">{a.label}</p>
                      <time dateTime={a.created_at} title={absoluteTime(a.created_at)} className="text-xs text-muted">
                        {relativeTime(a.created_at)}
                      </time>
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-2">
                      <Badge>{a.category}</Badge>
                      <code className="font-mono text-[11px] text-muted">{a.action}</code>
                    </div>
                  </li>
                ))}
              </ol>
            </section>
          ))}
          {next !== null && (
            <Button variant="outline" onClick={() => void loadMore()} loading={loadingMore}>
              Load older activity
            </Button>
          )}
        </div>
      )}
    </>
  );
}
