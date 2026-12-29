import * as Notifications from "expo-notifications";
import { Platform } from "react-native";
import type { Notification } from "../api/types";

/** Unread notifications the phone has not announced yet, oldest first. */
export function unannounced(items: Notification[], seen: string[]): Notification[] {
  const known = new Set(seen);
  return items.filter((n) => !n.read_at && !known.has(n.id)).reverse();
}

export async function ensureNotificationChannel(): Promise<void> {
  if (Platform.OS === "android") {
    await Notifications.setNotificationChannelAsync("jarvis", {
      name: "JARVIS",
      importance: Notifications.AndroidImportance.DEFAULT,
    });
  }
}

export async function notificationsAllowed(ask: boolean): Promise<boolean> {
  const current = await Notifications.getPermissionsAsync();
  if (current.granted) return true;
  if (!ask || !current.canAskAgain) return false;
  return (await Notifications.requestPermissionsAsync()).granted;
}

/** Shows at most three, then a summary, so a backlog never floods the phone. */
export async function announce(items: Notification[]): Promise<void> {
  if (!items.length || !(await notificationsAllowed(false))) return;
  await ensureNotificationChannel();
  const shown = items.slice(-3);
  for (const n of shown) {
    await Notifications.scheduleNotificationAsync({
      content: { title: n.title, body: n.body ?? undefined, data: { notificationId: n.id } },
      trigger: Platform.OS === "android" ? { channelId: "jarvis" } : null,
    });
  }
  if (items.length > shown.length) {
    await Notifications.scheduleNotificationAsync({
      content: { title: "JARVIS", body: `${items.length - shown.length} more notifications are waiting.` },
      trigger: Platform.OS === "android" ? { channelId: "jarvis" } : null,
    });
  }
}
