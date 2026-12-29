import * as Device from "expo-device";
import * as LocalAuthentication from "expo-local-authentication";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AppState, Platform } from "react-native";
import { pairDevice, unpairDevice, type ApiClient } from "../api/client";
import { endpoints, type Endpoints } from "../api/endpoints";
import type { User } from "../api/types";
import { checkServerUrl } from "../api/url";
import { resetSharedClient, sharedClient } from "../lib/checks";
import { fetchImpl } from "../lib/net";
import { DEFAULT_PREFS, store, tokenStore, type Prefs } from "../lib/store";
import { setBackgroundChecks } from "../lib/background";

type Status = "loading" | "unpaired" | "locked" | "ready";
const RELOCK_AFTER_MS = 60_000;

type SessionValue = {
  status: Status;
  server: string | null;
  user: User | null;
  api: Endpoints | null;
  client: ApiClient | null;
  prefs: Prefs;
  pair: (serverInput: string, code: string, name: string) => Promise<void>;
  unpair: () => Promise<void>;
  unlock: () => Promise<boolean>;
  updatePrefs: (p: Partial<Prefs>) => Promise<void>;
  defaultDeviceName: string;
};

const SessionContext = createContext<SessionValue | null>(null);

export function useSession(): SessionValue {
  const v = useContext(SessionContext);
  if (!v) throw new Error("useSession outside SessionProvider");
  return v;
}

/** Hook for screens that only render when paired and unlocked. */
export function useApi(): Endpoints {
  const { api } = useSession();
  if (!api) throw new Error("useApi before pairing");
  return api;
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [server, setServer] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [prefs, setPrefs] = useState<Prefs>(DEFAULT_PREFS);
  const backgroundAt = useRef<number | null>(null);

  const signedOut = useCallback(() => {
    setUser(null);
    setStatus("unpaired");
  }, []);

  const client = useMemo(() => (server ? sharedClient(server, signedOut) : null), [server, signedOut]);
  const api = useMemo(() => (client ? endpoints(client) : null), [client]);

  useEffect(() => {
    void (async () => {
      const [savedServer, refresh, savedPrefs] = await Promise.all([
        store.getServer(),
        tokenStore.getRefresh(),
        store.getPrefs(),
      ]);
      setPrefs(savedPrefs);
      if (!savedServer || !refresh) {
        setStatus("unpaired");
        return;
      }
      setServer(savedServer);
      setStatus(savedPrefs.biometricLock ? "locked" : "ready");
    })();
  }, []);

  // Lock again after the app has been in the background for a while, if the owner asked for a lock.
  useEffect(() => {
    const sub = AppState.addEventListener("change", (state) => {
      if (state === "background") backgroundAt.current = Date.now();
      if (state === "active" && backgroundAt.current !== null) {
        const away = Date.now() - backgroundAt.current;
        backgroundAt.current = null;
        if (prefs.biometricLock && away > RELOCK_AFTER_MS) setStatus((s) => (s === "ready" ? "locked" : s));
      }
    });
    return () => sub.remove();
  }, [prefs.biometricLock]);

  const pair = useCallback(async (serverInput: string, code: string, name: string) => {
    const checked = checkServerUrl(serverInput);
    if (!checked.ok) throw new Error(checked.reason);
    const platform = Platform.OS === "ios" ? "ios" : "android";
    const tokens = await pairDevice(fetchImpl, checked.url, { code, name: name.trim(), platform });
    await tokenStore.setRefresh(tokens.refresh_token);
    await store.setServer(checked.url);
    resetSharedClient();
    const c = sharedClient(checked.url, signedOut);
    c.setAccessToken(tokens.access_token);
    setServer(checked.url);
    setUser(tokens.user);
    setStatus("ready");
  }, [signedOut]);

  const unpair = useCallback(async () => {
    const token = await tokenStore.getRefresh();
    if (token && server) await unpairDevice(fetchImpl, server, token);
    await setBackgroundChecks(false).catch(() => undefined);
    await store.clear();
    resetSharedClient();
    setServer(null);
    setUser(null);
    setPrefs(DEFAULT_PREFS);
    setStatus("unpaired");
  }, [server]);

  const unlock = useCallback(async () => {
    const result = await LocalAuthentication.authenticateAsync({
      promptMessage: "Unlock JARVIS",
      cancelLabel: "Cancel",
    });
    if (result.success) setStatus("ready");
    return result.success;
  }, []);

  const updatePrefs = useCallback(
    async (p: Partial<Prefs>) => {
      const next = { ...prefs, ...p };
      await store.setPrefs(next);
      setPrefs(next);
    },
    [prefs],
  );

  const value = useMemo<SessionValue>(
    () => ({
      status,
      server,
      user,
      api,
      client,
      prefs,
      pair,
      unpair,
      unlock,
      updatePrefs,
      defaultDeviceName: Device.deviceName ?? Device.modelName ?? (Platform.OS === "ios" ? "iPhone" : "Android phone"),
    }),
    [status, server, user, api, client, prefs, pair, unpair, unlock, updatePrefs],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
