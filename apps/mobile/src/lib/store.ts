import * as SecureStore from "expo-secure-store";
import type { TokenStore } from "../api/client";

/**
 * Everything the app keeps on the phone, in the platform keystore (Android Keystore / iOS Keychain). The access
 * token is never stored; it lives in memory only. `WHEN_UNLOCKED_THIS_DEVICE_ONLY` keeps items out of backups
 * and off other devices.
 */
const OPTS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
};
const KEYS = {
  refresh: "jarvis.refresh",
  server: "jarvis.server",
  prefs: "jarvis.prefs",
  seen: "jarvis.seenNotifications",
} as const;

export type Prefs = {
  /** Read replies aloud after a voice question. */
  speakReplies: boolean;
  /** Check for new notifications in the background (off until the owner turns it on). */
  backgroundChecks: boolean;
  /** Ask for fingerprint or face before opening. */
  biometricLock: boolean;
};
export const DEFAULT_PREFS: Prefs = { speakReplies: true, backgroundChecks: false, biometricLock: false };

export const tokenStore: TokenStore = {
  getRefresh: () => SecureStore.getItemAsync(KEYS.refresh, OPTS),
  setRefresh: async (token) => {
    if (token) await SecureStore.setItemAsync(KEYS.refresh, token, OPTS);
    else await SecureStore.deleteItemAsync(KEYS.refresh, OPTS);
  },
};

export const store = {
  getServer: () => SecureStore.getItemAsync(KEYS.server, OPTS),
  setServer: (url: string) => SecureStore.setItemAsync(KEYS.server, url, OPTS),
  async getPrefs(): Promise<Prefs> {
    const raw = await SecureStore.getItemAsync(KEYS.prefs, OPTS);
    if (!raw) return DEFAULT_PREFS;
    try {
      return { ...DEFAULT_PREFS, ...(JSON.parse(raw) as Partial<Prefs>) };
    } catch {
      return DEFAULT_PREFS;
    }
  },
  setPrefs: (p: Prefs) => SecureStore.setItemAsync(KEYS.prefs, JSON.stringify(p), OPTS),
  async getSeen(): Promise<string[]> {
    const raw = await SecureStore.getItemAsync(KEYS.seen, OPTS);
    try {
      return raw ? (JSON.parse(raw) as string[]) : [];
    } catch {
      return [];
    }
  },
  setSeen: (ids: string[]) => SecureStore.setItemAsync(KEYS.seen, JSON.stringify(ids.slice(0, 100)), OPTS),
  /** Forget everything (after unpairing). */
  async clear(): Promise<void> {
    await Promise.all(Object.values(KEYS).map((k) => SecureStore.deleteItemAsync(k, OPTS)));
  },
};
