import { api } from "@/lib/api";

/** Paired phones (Phase 17, ADR 0018). */
export type Pairing = { code: string; expires_at: string };
export type Device = {
  id: string;
  name: string;
  platform: "android" | "ios";
  created_at: string;
  last_seen_at: string | null;
  active: boolean;
};

export const devices = {
  list: () => api<Device[]>("/api/v1/devices"),
  createPairing: () => api<Pairing>("/api/v1/devices/pairings", { method: "POST" }),
  cancelPairing: () => api<void>("/api/v1/devices/pairings", { method: "DELETE" }),
  remove: (id: string) => api<void>(`/api/v1/devices/${encodeURIComponent(id)}`, { method: "DELETE" }),
};

/** Whole seconds left until `expiresAt`, never negative. */
export function secondsLeft(expiresAt: string, now: number = Date.now()): number {
  return Math.max(0, Math.floor((new Date(expiresAt).getTime() - now) / 1000));
}

export function formatCountdown(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}
