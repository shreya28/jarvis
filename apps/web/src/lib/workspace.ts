/** Workspace API client (Phase 8, ADR 0009): projects, files, history, commands, preview and live events. */

import { api, ApiError, getAccessToken, raw, refreshSession, toProblem } from "@/lib/api";
import { roleTitle } from "@/lib/forge";

export type Template = "blank" | "python" | "web" | "research";
export type Project = { id: string; name: string; description: string; created_at: string; updated_at: string };
export type WsFile = { path: string; size: number; language: string; version: number | null; text: boolean; modified_at: string };
export type FileContent = { path: string; content: string; version: number; language: string };
export type FileSaved = { path: string; version: number; operation: string };
export type Version = {
  version: number;
  operation: "created" | "edited" | "deleted" | "renamed" | "restored";
  actor: string;
  deleted: boolean;
  size: number;
  note: string | null;
  run_id: string | null;
  command_id: string | null;
  created_at: string;
};
export type Diff = { path: string; version: number; diff: string; added: number; removed: number };
export type CommandStatus = "running" | "succeeded" | "failed" | "timed_out" | "refused";
export type CommandRun = {
  id: string;
  command: string;
  actor: string;
  status: CommandStatus;
  exit_code: number | null;
  output: string;
  truncated: boolean;
  duration_ms: number | null;
  run_id: string | null;
  created_at: string;
  finished_at: string | null;
};
export type TimelineItem =
  | { kind: "file"; at: string; actor: string; path: string; version: number; operation: Version["operation"]; note: string | null; run_id: string | null; command_id: string | null }
  | { kind: "command"; at: string; actor: string; command: string; status: CommandStatus; exit_code: number | null; id: string; run_id: string | null }
  | { kind: "run"; at: string; actor: string; goal: string; status: string; id: string };
export type SearchHit = { path: string; line: number; text: string };
export type Presence = { id: string; who: string; label: string; path: string | null };

/** Returned by a save when the file moved on since the editor loaded it. */
export type EditConflict = {
  code: "edit-conflict";
  detail: string;
  path: string;
  current_version: number;
  current: string;
  merged: string;
  conflicts: number;
  changed_by: string;
};

export class ConflictError extends Error {
  constructor(readonly conflict: EditConflict) {
    super(conflict.detail);
    this.name = "ConflictError";
  }
}

const W = "/api/v1/workspace";
const enc = encodeURIComponent;

export const workspace = {
  projects: () => api<Project[]>(`${W}/projects`),
  project: (id: string) => api<Project>(`${W}/projects/${id}`),
  createProject: (name: string, description: string, template: Template) =>
    api<Project>(`${W}/projects`, { method: "POST", body: JSON.stringify({ name, description, template }) }),
  updateProject: (id: string, changes: { name?: string; description?: string }) =>
    api<Project>(`${W}/projects/${id}`, { method: "PATCH", body: JSON.stringify(changes) }),
  deleteProject: (id: string) => api<void>(`${W}/projects/${id}`, { method: "DELETE" }),
  files: (id: string) => api<WsFile[]>(`${W}/projects/${id}/files`),
  read: (id: string, path: string) => api<FileContent>(`${W}/projects/${id}/file?path=${enc(path)}`),
  /** Saves a file. Throws ConflictError (with a merge to review) when someone else changed it meanwhile. */
  async save(id: string, path: string, content: string, baseVersion: number | null, create = false): Promise<FileSaved> {
    const init: RequestInit = {
      method: "PUT",
      body: JSON.stringify({ path, content, base_version: baseVersion, create }),
    };
    let res = await raw(`${W}/projects/${id}/file`, init);
    if (res.status === 401 && (await refreshSession())) res = await raw(`${W}/projects/${id}/file`, init);
    if (res.status === 409) {
      const body = (await res.clone().json()) as Partial<EditConflict>;
      if (body.code === "edit-conflict") throw new ConflictError(body as EditConflict);
    }
    if (!res.ok) throw new ApiError(await toProblem(res));
    return (await res.json()) as FileSaved;
  },
  remove: (id: string, path: string) => api<FileSaved>(`${W}/projects/${id}/file?path=${enc(path)}`, { method: "DELETE" }),
  rename: (id: string, from: string, to: string) =>
    api<FileSaved>(`${W}/projects/${id}/rename`, { method: "POST", body: JSON.stringify({ from, to }) }),
  history: (id: string, path: string) => api<Version[]>(`${W}/projects/${id}/history?path=${enc(path)}`),
  diff: (id: string, path: string, version: number) =>
    api<Diff>(`${W}/projects/${id}/diff?path=${enc(path)}&version=${version}`),
  restore: (id: string, path: string, version: number) =>
    api<FileSaved>(`${W}/projects/${id}/restore`, { method: "POST", body: JSON.stringify({ path, version }) }),
  rescan: (id: string) => api<{ changed: { path: string; operation: string; version: number }[] }>(`${W}/projects/${id}/rescan`, { method: "POST" }),
  search: (id: string, q: string) => api<{ matches: SearchHit[] }>(`${W}/projects/${id}/search?q=${enc(q)}`),
  timeline: (id: string) => api<{ items: TimelineItem[] }>(`${W}/projects/${id}/timeline?limit=150`),
  commands: (id: string) => api<CommandRun[]>(`${W}/projects/${id}/commands?limit=20`),
  command: (id: string, commandId: string) => api<CommandRun>(`${W}/projects/${id}/commands/${commandId}`),
  run: (id: string, command: string) =>
    api<CommandRun>(`${W}/projects/${id}/commands`, { method: "POST", body: JSON.stringify({ command }) }),
  commandHelp: () => api<{ help: string; sandboxed: boolean }>(`${W}/commands/help`),
  previewBase: (id: string) => api<{ base: string; expires_in: number }>(`${W}/projects/${id}/preview-token`, { method: "POST" }),
};

// ------------------------------------------------------------------------------------- live events

export type LiveEvent =
  | { type: "ready"; socket: string; presence: Presence[] }
  | { type: "presence"; presence: Presence[] }
  | { type: "file_changed"; path: string; version: number; actor: string; operation: string }
  | { type: "command_started"; id: string; command: string; actor: string }
  | { type: "command_output"; id: string; text: string }
  | { type: "command_finished"; id: string; status: CommandStatus; exit_code: number | null; files_changed: string[] };

/**
 * Opens the project socket and keeps it open (reconnecting with backoff). Returns a function that closes it
 * and one that reports which file this tab has open (presence).
 */
export function connectLive(
  projectId: string,
  label: string,
  onEvent: (e: LiveEvent) => void,
  onState: (connected: boolean) => void,
): { close: () => void; setPath: (path: string | null) => void } {
  let ws: WebSocket | null = null;
  let closed = false;
  let attempt = 0;
  let path: string | null = null;
  let timer: number | undefined;

  const send = () => {
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "presence", path, label }));
  };

  const open = async () => {
    if (closed) return;
    if (!getAccessToken()) await refreshSession().catch(() => null);
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${proto}//${location.host}${W}/projects/${projectId}/live`);
    ws = socket;
    socket.onopen = () => socket.send(JSON.stringify({ type: "auth", token: getAccessToken() ?? "" }));
    socket.onmessage = (m) => {
      let event: LiveEvent;
      try {
        event = JSON.parse(String(m.data)) as LiveEvent;
      } catch {
        return;
      }
      if (event.type === "ready") {
        attempt = 0;
        onState(true);
        send();
      }
      onEvent(event);
    };
    socket.onclose = (e) => {
      onState(false);
      if (closed || e.code === 4404 || e.code === 4403) return;
      attempt += 1;
      const delay = Math.min(30_000, 1000 * 2 ** Math.min(attempt, 5));
      timer = window.setTimeout(() => void open(), e.code === 4401 ? 500 : delay);
    };
  };
  void open();
  return {
    close: () => {
      closed = true;
      window.clearTimeout(timer);
      ws?.close();
    },
    setPath: (p) => {
      path = p;
      send();
    },
  };
}

// ----------------------------------------------------------------------------------------- helpers

export type TreeNode = { name: string; path: string; folder: boolean; children: TreeNode[]; file?: WsFile };

/** Builds a sorted folder tree (folders first) from flat file paths. */
export function buildTree(files: WsFile[]): TreeNode[] {
  const root: TreeNode = { name: "", path: "", folder: true, children: [] };
  for (const f of files) {
    const parts = f.path.split("/");
    let node = root;
    parts.forEach((part, i) => {
      const path = parts.slice(0, i + 1).join("/");
      const last = i === parts.length - 1;
      let child = node.children.find((c) => c.name === part && c.folder === !last);
      if (!child) {
        child = { name: part, path, folder: !last, children: [], file: last ? f : undefined };
        node.children.push(child);
      }
      node = child;
    });
  }
  const sort = (n: TreeNode) => {
    n.children.sort((a, b) => (a.folder === b.folder ? a.name.localeCompare(b.name) : a.folder ? -1 : 1));
    n.children.forEach(sort);
  };
  sort(root);
  return root.children;
}

const FIXED_ACTORS: Record<string, string> = {
  owner: "You",
  command: "A command",
  external: "Outside JARVIS",
};

/** "You", "Coding Agent", "A command"… */
export function actorLabel(actor: string, agentTitles: Record<string, string> = {}): string {
  if (actor === "forge") return "JARVIS Forge";
  if (actor.startsWith("forge-")) return `Forge ${roleTitle(actor)}`;
  return FIXED_ACTORS[actor] ?? agentTitles[actor] ?? `${actor.charAt(0).toUpperCase()}${actor.slice(1)} Agent`;
}

export function isDocument(path: string): boolean {
  return /\.(md|markdown)$/i.test(path);
}

export function isPreviewable(path: string): boolean {
  return /\.html?$/i.test(path);
}

export function slugify(text: string, fallback = "note"): string {
  const s = text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 48);
  return s || fallback;
}

/** Mirrors the server's path rules closely enough to explain problems before saving. */
export function pathProblem(path: string): string | null {
  const p = path.trim().replace(/\\/g, "/");
  if (!p) return "Enter a file name, like notes.md or src/app.py.";
  if (p.startsWith("/") || /^[A-Za-z]:/.test(p) || p.startsWith("~")) return "Use a path inside the project.";
  const parts = p.split("/").filter((x) => x && x !== ".");
  if (parts.some((x) => x === "..")) return "Paths cannot go outside the project.";
  if (parts.some((x) => x.startsWith("."))) return "Names starting with a dot are not allowed.";
  if (parts.some((x) => !/^[A-Za-z0-9_\-. ()+@=,]+$/.test(x) || /[ .]$/.test(x)))
    return "Use letters, numbers, spaces and - _ . ( ) only.";
  return null;
}

export const STATUS_LABEL: Record<CommandStatus, string> = {
  running: "Running",
  succeeded: "Succeeded",
  failed: "Failed",
  timed_out: "Timed out",
  refused: "Not allowed",
};
