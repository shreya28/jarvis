"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { approvals, notifications } from "@/lib/api";

type Ctx = { unread: number; pendingApprovals: number; refresh: () => Promise<void>; setUnread: (n: number) => void };
const NotificationsContext = createContext<Ctx | null>(null);

const POLL_MS = 30_000;

/** Shares the unread count (and agent approvals waiting) between the top bar, the sidebar and the pages. */
export function NotificationsProvider({ children }: { children: ReactNode }) {
  const [unread, setUnread] = useState(0);
  const [pendingApprovals, setPendingApprovals] = useState(0);

  const refresh = useCallback(async () => {
    try {
      const [res, waiting] = await Promise.all([
        notifications.list({ unreadOnly: true, limit: 1 }),
        approvals.list("pending"),
      ]);
      setUnread(res.unread);
      setPendingApprovals(waiting.pending);
    } catch {
      // Keep the last known count; the API status panel reports connectivity problems.
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial fetch
    void refresh();
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, POLL_MS);
    return () => window.clearInterval(id);
  }, [refresh]);

  return <NotificationsContext.Provider value={{ unread, pendingApprovals, refresh, setUnread }}>{children}</NotificationsContext.Provider>;
}

export function useNotifications(): Ctx {
  const ctx = useContext(NotificationsContext);
  if (!ctx) throw new Error("useNotifications must be used inside <NotificationsProvider>");
  return ctx;
}
