"use client";

import Link from "next/link";
import { useState } from "react";
import { AlertTriangle, Bell, CheckCheck, CheckCircle2, Info, XCircle } from "lucide-react";
import { Alert, Button, EmptyState, PageHeader, Segmented, Skeleton } from "@/components/ui";
import { notifications, type Notification, type NotificationLevel } from "@/lib/api";
import { cn } from "@/lib/cn";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useNotifications } from "@/lib/notifications-context";
import { useAsync } from "@/lib/use-async";

const ICONS: Record<NotificationLevel, React.ReactNode> = {
  info: <Info className="size-4 text-accent" aria-hidden />,
  success: <CheckCircle2 className="size-4 text-success" aria-hidden />,
  warning: <AlertTriangle className="size-4 text-warning" aria-hidden />,
  error: <XCircle className="size-4 text-danger" aria-hidden />,
};

export default function NotificationsPage() {
  const [filter, setFilter] = useState<"all" | "unread">("all");
  const { setUnread } = useNotifications();
  const list = useAsync(() => notifications.list({ unreadOnly: filter === "unread", limit: 100 }), [filter]);
  const [busy, setBusy] = useState(false);

  const markRead = async (n: Notification) => {
    if (n.read_at || list.status !== "ready") return;
    await notifications.markRead(n.id);
    const data = await list.reload();
    if (data) setUnread(data.unread);
  };

  const markAll = async () => {
    setBusy(true);
    try {
      await notifications.markAllRead();
      const data = await list.reload();
      if (data) setUnread(data.unread);
    } finally {
      setBusy(false);
    }
  };

  const unread = list.status === "ready" ? list.data.unread : 0;

  return (
    <>
      <PageHeader
        title="Notifications"
        description="Alerts raised by JARVIS modules for real events, such as security changes."
        actions={
          <Button variant="outline" onClick={() => void markAll()} disabled={!unread} loading={busy}>
            <CheckCheck className="size-4" aria-hidden />
            Mark all read
          </Button>
        }
      />
      <div className="mb-4">
        <Segmented
          label="Filter notifications"
          value={filter}
          onChange={setFilter}
          options={[
            { value: "all", label: "All" },
            { value: "unread", label: unread ? `Unread (${unread})` : "Unread" },
          ]}
        />
      </div>

      {list.status === "loading" && (
        <div className="space-y-2">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-20" />
          ))}
        </div>
      )}
      {list.status === "error" && <Alert requestId={list.error.requestId}>{list.error.message}</Alert>}
      {list.status === "ready" && list.data.items.length === 0 && (
        <EmptyState icon={<Bell className="size-6" />} title={filter === "unread" ? "No unread notifications" : "No notifications yet"}>
          JARVIS only notifies you about things that actually happened.
        </EmptyState>
      )}
      {list.status === "ready" && list.data.items.length > 0 && (
        <ul className="divide-y divide-border overflow-hidden rounded-[var(--radius-lg)] border border-border bg-surface/70">
          {list.data.items.map((n) => (
            <li key={n.id} className={cn("flex gap-4 px-5 py-4", !n.read_at && "bg-accent-soft/40")}>
              <div className="mt-0.5">{ICONS[n.level as NotificationLevel] ?? ICONS.info}</div>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                  <p className="font-medium text-ink">
                    {!n.read_at && <span className="sr-only">Unread: </span>}
                    {n.title}
                  </p>
                  <time dateTime={n.created_at} title={absoluteTime(n.created_at)} className="text-xs text-muted">
                    {relativeTime(n.created_at)}
                  </time>
                </div>
                {n.body && <p className="mt-1 text-sm text-ink-2">{n.body}</p>}
                <div className="mt-2 flex items-center gap-3 text-xs">
                  {n.link && (
                    <Link href={n.link} className="text-accent hover:underline" onClick={() => void markRead(n)}>
                      Open
                    </Link>
                  )}
                  {!n.read_at && (
                    <button type="button" className="text-muted hover:text-ink" onClick={() => void markRead(n)}>
                      Mark read
                    </button>
                  )}
                  <span className="text-muted">· {n.source}</span>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
