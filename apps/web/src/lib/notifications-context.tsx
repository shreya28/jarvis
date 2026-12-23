"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { notifications } from "@/lib/api";

type Ctx = { unread: number; refresh: () => Promise<void>; setUnread: (n: number) => void };
const NotificationsContext = createContext<Ctx | null>(null);

const POLL_MS = 30_000;

/** Shares the unread count between the top bar, the sidebar and the notifications page. */
export function NotificationsProvider({ children }: { children: ReactNode }) {
  const [unread, setUnread] = useState(0);

  const refresh = useCallback(async () => {
    try {
      const res = await notifications.list({ unreadOnly: true, limit: 1 });
      setUnread(res.unread);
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

  return <NotificationsContext.Provider value={{ unread, refresh, setUnread }}>{children}</NotificationsContext.Provider>;
}

export function useNotifications(): Ctx {
  const ctx = useContext(NotificationsContext);
  if (!ctx) throw new Error("useNotifications must be used inside <NotificationsProvider>");
  return ctx;
}
