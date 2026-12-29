import type { ApiClient } from "./client";
import { ApiError } from "./client";
import { parseSse } from "./sse";
import type {
  Approval,
  Conversation,
  ConversationDetail,
  MemoryItem,
  MemoryList,
  Message,
  NotificationList,
  Project,
  Run,
  Task,
  TaskStatus,
  Transcript,
} from "./types";

const V1 = "/api/v1";
const q = (params: Record<string, string | number | undefined>) => {
  const parts = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== "")
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`);
  return parts.length ? `?${parts.join("&")}` : "";
};

export type StreamHandlers = {
  onMeta?: (meta: { conversation_id: string; title: string }) => void;
  onDelta: (text: string) => void;
  onTool?: (name: string) => void;
};

export function endpoints(api: ApiClient) {
  return {
    conversations: {
      list: (limit = 30) => api.request<Conversation[]>(`${V1}/conversations${q({ limit })}`),
      get: (id: string) => api.request<ConversationDetail>(`${V1}/conversations/${encodeURIComponent(id)}`),
      create: () => api.request<Conversation>(`${V1}/conversations`, { method: "POST", json: {} }),
      /** Sends a message and reads the streamed reply. Resolves with the saved assistant message. */
      send: async (id: string, content: string, h: StreamHandlers): Promise<Message> => {
        const res = await api.raw(`${V1}/conversations/${encodeURIComponent(id)}/messages`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
          body: JSON.stringify({ content }),
        });
        if (!res.ok) {
          let detail = `Request failed (${res.status}).`;
          try {
            const b = (await res.json()) as { detail?: string };
            if (typeof b.detail === "string") detail = b.detail;
          } catch {
            // ignore
          }
          throw new ApiError(res.status, detail);
        }
        let final: Message | null = null;
        const handle = (event: string, data: unknown) => {
          const d = (data ?? {}) as Record<string, unknown>;
          if (event === "meta") h.onMeta?.(d as { conversation_id: string; title: string });
          else if (event === "delta" && typeof d.text === "string") h.onDelta(d.text);
          else if (event === "tool" && typeof d.name === "string") h.onTool?.(d.name);
          else if ((event === "done" || event === "error") && d.message) final = d.message as Message;
        };
        const reader = res.body?.getReader();
        if (!reader) {
          // No streaming support: parse the whole body at once.
          const { events } = parseSse((await res.text()) + "\n\n");
          events.forEach((e) => handle(e.event, e.data));
        } else {
          const decoder = new TextDecoder();
          let buffer = "";
          for (;;) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const { events, rest } = parseSse(buffer);
            buffer = rest;
            events.forEach((e) => handle(e.event, e.data));
          }
          const { events } = parseSse(buffer + "\n\n");
          events.forEach((e) => handle(e.event, e.data));
        }
        if (!final) throw new ApiError(502, "The reply was cut off. Try again.");
        return final;
      },
    },
    voice: {
      transcribe: (audio: Uint8Array, contentType = "audio/mp4") =>
        api.request<Transcript>(`${V1}/voice/transcribe`, {
          method: "POST",
          headers: { "Content-Type": contentType },
          body: audio as unknown as BodyInit,
        }),
      speak: async (text: string): Promise<ArrayBuffer> => {
        const res = await api.raw(`${V1}/voice/speak`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "audio/wav" },
          body: JSON.stringify({ text: text.slice(0, 2000) }),
        });
        if (!res.ok) throw new ApiError(res.status, "JARVIS could not read that aloud.");
        return res.arrayBuffer();
      },
    },
    notifications: {
      list: (limit = 50) => api.request<NotificationList>(`${V1}/notifications${q({ limit })}`),
      read: (id: string) =>
        api.request<void>(`${V1}/notifications/${encodeURIComponent(id)}/read`, { method: "POST" }),
      readAll: () => api.request<void>(`${V1}/notifications/read-all`, { method: "POST" }),
    },
    memory: {
      list: (search?: string) => api.request<MemoryList>(`${V1}/memory/items${q({ q: search, limit: 50 })}`),
      create: (item: { subject: string; content: string; kind: string }) =>
        api.request<MemoryItem>(`${V1}/memory/items`, { method: "POST", json: item }),
    },
    tasks: {
      list: (status?: TaskStatus) => api.request<Task[]>(`${V1}/productivity/tasks${q({ status })}`),
      create: (task: { title: string; priority: Task["priority"]; due_on?: string | null }) =>
        api.request<Task>(`${V1}/productivity/tasks`, { method: "POST", json: task }),
      setStatus: (id: string, status: TaskStatus) =>
        api.request<Task>(`${V1}/productivity/tasks/${encodeURIComponent(id)}`, {
          method: "PATCH",
          json: { status },
        }),
    },
    projects: {
      list: () => api.request<Project[]>(`${V1}/workspace/projects`),
    },
    agents: {
      runs: (projectId?: string) =>
        api.request<{ items: Run[] }>(`${V1}/agents/runs${q({ limit: 30, project_id: projectId })}`),
      approvals: () => api.request<{ items: Approval[]; pending: number }>(`${V1}/approvals`),
      approve: (id: string, confirm?: string) =>
        api.request<Approval>(`${V1}/approvals/${encodeURIComponent(id)}/approve`, {
          method: "POST",
          json: confirm ? { confirm } : {},
        }),
      reject: (id: string) =>
        api.request<Approval>(`${V1}/approvals/${encodeURIComponent(id)}/reject`, { method: "POST", json: {} }),
    },
  };
}

export type Endpoints = ReturnType<typeof endpoints>;
