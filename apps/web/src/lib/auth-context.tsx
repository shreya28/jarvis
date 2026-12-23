"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { auth, refreshSession, sessions, type User } from "@/lib/api";

type AuthState =
  | { status: "loading"; user: null }
  | { status: "signed-out"; user: null }
  | { status: "signed-in"; user: User };

type AuthContextValue = AuthState & {
  signIn: (email: string, password: string) => Promise<void>;
  setUp: (email: string, displayName: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  signOutEverywhere: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading", user: null });

  useEffect(() => {
    let cancelled = false;
    // refreshSession is single-flight, so React strict-mode double effects cannot burn the cookie twice.
    refreshSession()
      .then((session) => {
        if (cancelled) return;
        setState(session ? { status: "signed-in", user: session.user } : { status: "signed-out", user: null });
      })
      .catch(() => {
        if (!cancelled) setState({ status: "signed-out", user: null });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    const body = await auth.login(email, password);
    setState({ status: "signed-in", user: body.user });
  }, []);

  const setUp = useCallback(async (email: string, displayName: string, password: string) => {
    const body = await auth.register(email, displayName, password);
    setState({ status: "signed-in", user: body.user });
  }, []);

  const signOut = useCallback(async () => {
    try {
      await auth.logout();
    } finally {
      setState({ status: "signed-out", user: null });
    }
  }, []);

  const signOutEverywhere = useCallback(async () => {
    try {
      await sessions.logoutAll();
    } finally {
      setState({ status: "signed-out", user: null });
    }
  }, []);

  const value = useMemo(
    () => ({ ...state, signIn, setUp, signOut, signOutEverywhere }),
    [state, signIn, setUp, signOut, signOutEverywhere],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
