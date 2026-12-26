"use client";

import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { RefreshCw } from "lucide-react";
import { Alert, Button } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { isPreviewable, workspace, type LiveEvent, type WsFile } from "@/lib/workspace";

/**
 * Shows a project's HTML page in a sandboxed iframe. The page is served by JARVIS with a short-lived
 * preview link and a CSP sandbox: scripts run, but it cannot reach JARVIS, your session or the network.
 */
export function PreviewPanel({
  projectId,
  files,
  preferred,
  subscribe,
}: {
  projectId: string;
  files: WsFile[];
  preferred: string | null;
  subscribe: (fn: (e: LiveEvent) => void) => () => void;
}) {
  const selectId = useId();
  const pages = useMemo(() => files.filter((f) => isPreviewable(f.path)).map((f) => f.path), [files]);
  // The page picked here wins; otherwise the HTML file open in the editor; otherwise index.html.
  const [page, setPage] = useState<string | null>(null);
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const current = useMemo(() => {
    if (page && pages.includes(page)) return page;
    if (preferred && pages.includes(preferred)) return preferred;
    return pages.includes("index.html") ? "index.html" : (pages[0] ?? null);
  }, [page, preferred, pages]);

  const reload = useCallback(async () => {
    if (!current) return;
    try {
      const { base } = await workspace.previewBase(projectId);
      setSrc(`${base}${current.split("/").map(encodeURIComponent).join("/")}?t=${Date.now()}`);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError) setError(err);
    }
  }, [projectId, current]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch a fresh preview link when the page changes
    void reload();
  }, [reload]);

  // Reload when a page, style or script in the project changes.
  useEffect(
    () =>
      subscribe((e) => {
        if (e.type === "file_changed" && /\.(html?|css|js|mjs|svg|json)$/i.test(e.path)) void reload();
      }),
    [subscribe, reload],
  );

  if (!pages.length) {
    return (
      <p className="text-sm text-muted">
        No HTML page in this project yet. Create <code className="font-mono">index.html</code> to see it here.
      </p>
    );
  }

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex items-center gap-2">
        <label htmlFor={selectId} className="sr-only">
          Page to preview
        </label>
        <select
          id={selectId}
          value={current ?? ""}
          onChange={(e) => setPage(e.target.value)}
          className="h-9 min-w-0 flex-1 rounded-[var(--radius-md)] border border-border bg-bg-elevated px-2 text-sm text-ink"
        >
          {pages.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
        <Button variant="outline" onClick={() => void reload()} aria-label="Reload preview">
          <RefreshCw className="size-4" aria-hidden />
        </Button>
      </div>
      {error && <Alert requestId={error.requestId}>{error.message}</Alert>}
      {src && (
        <iframe
          key={src}
          src={src}
          title={`Preview of ${current}`}
          sandbox="allow-scripts allow-forms allow-modals"
          referrerPolicy="no-referrer"
          className="min-h-[420px] w-full flex-1 rounded-[var(--radius-md)] border border-border bg-white"
        />
      )}
      <p className="text-xs text-muted">
        Sandboxed: the page can run its own scripts but cannot call JARVIS, read your session or load
        anything from the internet.
      </p>
    </div>
  );
}
