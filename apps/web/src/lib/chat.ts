import { api, ApiError, raw, refreshSession, toProblem } from "@/lib/api";

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: "complete" | "error";
  error: string | null;
  model_ref: string | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  cost_usd: number | null;
  latency_ms: number | null;
  tool_trace: { id: string; name: string; arguments: string; ok: boolean }[];
  fallback_from: string | null;
  /** Memories given to the model for this reply. */
  memory_refs?: MemoryRef[];
  created_at: string;
};

export type MemoryRef = { id: string; kind: string; subject: string; content: string };

export type Conversation = {
  id: string;
  title: string;
  model_ref: string | null;
  created_at: string;
  updated_at: string;
};
export type ConversationDetail = Conversation & { messages: ChatMessage[] };

export type ProviderStatus = {
  id: "ollama" | "gemini" | "openrouter" | "xai";
  name: string;
  local: boolean;
  configured: boolean;
  reachable: boolean | null;
  models: string[];
  error: string | null;
};

export type UsageRow = {
  model_ref: string;
  replies: number;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: number | null;
  cost_complete: boolean;
};

export const conversations = {
  list: (q?: string) =>
    api<Conversation[]>(`/api/v1/conversations${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  create: (body: { title?: string; model_ref?: string | null } = {}) =>
    api<Conversation>("/api/v1/conversations", { method: "POST", body: JSON.stringify(body) }),
  get: (id: string) => api<ConversationDetail>(`/api/v1/conversations/${encodeURIComponent(id)}`),
  update: (id: string, body: { title?: string; model_ref?: string | null }) =>
    api<Conversation>(`/api/v1/conversations/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  remove: (id: string) => api<void>(`/api/v1/conversations/${encodeURIComponent(id)}`, { method: "DELETE" }),
};

export const llm = {
  providers: () => api<ProviderStatus[]>("/api/v1/llm/providers"),
  usage: () => api<UsageRow[]>("/api/v1/llm/usage"),
};

// ------------------------------------------------------------------ streaming

export type StreamEvent =
  | { event: "meta"; data: { conversation_id: string; user_message_id: string; assistant_message_id: string; title: string; model_chain: string[] } }
  | { event: "model"; data: { model_ref: string } }
  | { event: "fallback"; data: { from: string; to: string; reason: string } }
  | { event: "memory"; data: { items: MemoryRef[] } }
  | { event: "delta"; data: { text: string } }
  | { event: "tool"; data: { id: string; name: string; state: "running" | "ok" | "error" } }
  | { event: "done"; data: { message: ChatMessage } }
  | { event: "error"; data: { message: ChatMessage } };

/** Incremental Server-Sent Events parser: feed text chunks, get complete events back. */
export class SseParser {
  private buffer = "";

  push(chunk: string): StreamEvent[] {
    this.buffer += chunk.replace(/\r\n/g, "\n");
    const out: StreamEvent[] = [];
    let idx: number;
    while ((idx = this.buffer.indexOf("\n\n")) !== -1) {
      const block = this.buffer.slice(0, idx);
      this.buffer = this.buffer.slice(idx + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (!data.length) continue;
      try {
        out.push({ event, data: JSON.parse(data.join("\n")) } as StreamEvent);
      } catch {
        // ignore malformed blocks
      }
    }
    return out;
  }
}

/**
 * POST a message and stream the reply. Resolves when the stream ends.
 * Throws ApiError for HTTP errors before streaming starts (e.g. 429), and AbortError when stopped.
 */
export async function streamReply(
  conversationId: string,
  body: { content: string; model_ref?: string | null },
  onEvent: (ev: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const path = `/api/v1/conversations/${encodeURIComponent(conversationId)}/messages`;
  const init: RequestInit = { method: "POST", body: JSON.stringify(body), signal, headers: { Accept: "text/event-stream" } };
  let res = await raw(path, init);
  if (res.status === 401 && (await refreshSession())) res = await raw(path, init);
  if (!res.ok || !res.body) throw new ApiError(await toProblem(res));

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  const parser = new SseParser();
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    for (const ev of parser.push(value)) onEvent(ev);
  }
}

export function formatModel(ref: string | null): string {
  if (!ref) return "unknown model";
  const [provider, ...rest] = ref.split(":");
  return `${rest.join(":")} · ${provider}`;
}
