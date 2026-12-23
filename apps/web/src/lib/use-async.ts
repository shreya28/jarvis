"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";

export type AsyncState<T> =
  | { status: "loading"; data: null; error: null }
  | { status: "error"; data: null; error: ApiError }
  | { status: "ready"; data: T; error: null };

function toApiError(err: unknown): ApiError {
  if (err instanceof ApiError) return err;
  return new ApiError({ type: "about:blank", title: "Unexpected error", status: 0, detail: "Something went wrong. Please try again." });
}

/** Load data on mount; `reload()` refetches. Keeps previous data visible while reloading. */
export function useAsync<T>(fetcher: () => Promise<T>, deps: unknown[] = []) {
  const [state, setState] = useState<AsyncState<T>>({ status: "loading", data: null, error: null });
  const fetcherRef = useRef(fetcher);
  useLayoutEffect(() => {
    fetcherRef.current = fetcher;
  });

  const reload = useCallback(async () => {
    try {
      const data = await fetcherRef.current();
      setState({ status: "ready", data, error: null });
      return data;
    } catch (err) {
      setState({ status: "error", data: null, error: toApiError(err) });
      return null;
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial load
    setState({ status: "loading", data: null, error: null });
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- caller controls deps
  }, deps);

  return { ...state, reload, setData: (data: T) => setState({ status: "ready", data, error: null }) };
}
