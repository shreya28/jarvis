import { ApiClient } from "../api/client";
import { endpoints } from "../api/endpoints";
import { announce, unannounced } from "./notify";
import { store, tokenStore } from "./store";
import { fetchImpl } from "./net";

let shared: ApiClient | null = null;

/** One client per JS runtime, so two refreshes never race (a reused refresh token ends the device). */
export function sharedClient(baseUrl: string, onSignedOut?: () => void): ApiClient {
  if (!shared || shared.baseUrl !== baseUrl) shared = new ApiClient(baseUrl, tokenStore, fetchImpl, onSignedOut);
  return shared;
}

export function resetSharedClient(): void {
  shared = null;
}

/** Fetches notifications and announces new unread ones on the phone. Returns how many were announced. */
export async function checkForNotifications(): Promise<number> {
  const server = await store.getServer();
  if (!server || !(await tokenStore.getRefresh())) return 0;
  const api = endpoints(sharedClient(server));
  const list = await api.notifications.list(30);
  const seen = await store.getSeen();
  const fresh = unannounced(list.items, seen);
  await announce(fresh);
  await store.setSeen([...fresh.map((n) => n.id), ...seen]);
  return fresh.length;
}
