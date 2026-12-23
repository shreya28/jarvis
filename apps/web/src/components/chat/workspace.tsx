"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ArrowUp, MessageSquarePlus, Pencil, Search, Square, Trash2, Wrench } from "lucide-react";
import { MessageView, toolLabel } from "@/components/chat/message-view";
import { ModelPicker } from "@/components/chat/model-picker";
import { Markdown } from "@/components/chat/markdown";
import { JarvisOrb, ORB_LABELS, type OrbState } from "@/components/orb/jarvis-orb";
import { Alert, Badge, Button, Skeleton } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  conversations,
  formatModel,
  llm,
  streamReply,
  type ChatMessage,
  type Conversation,
  type ProviderStatus,
} from "@/lib/chat";
import { cn } from "@/lib/cn";
import { relativeTime } from "@/lib/format";

type Live = {
  text: string;
  model: string | null;
  tools: { id: string; name: string; state: "running" | "ok" | "error" }[];
  fallback: string | null;
};

function useProviders() {
  const [providers, setProviders] = useState<ProviderStatus[] | null>(null);
  useEffect(() => {
    llm
      .providers()
      .then(setProviders)
      .catch(() => setProviders([]));
  }, []);
  return providers;
}

function ConfirmDelete({
  title,
  count,
  onCancel,
  onConfirm,
  busy,
}: {
  title: string;
  count: number;
  onCancel: () => void;
  onConfirm: () => void;
  busy: boolean;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    cancelRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onCancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/55 px-4">
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="del-title"
        aria-describedby="del-desc"
        className="w-full max-w-md rounded-[var(--radius-lg)] border border-border-strong bg-surface p-6 shadow-2xl"
      >
        <h2 id="del-title" className="text-lg font-semibold text-ink">
          Delete this conversation?
        </h2>
        <p id="del-desc" className="mt-2 text-sm text-ink-2">
          “{title}” and its {count} {count === 1 ? "message" : "messages"} will be permanently deleted. This cannot
          be undone.
        </p>
        <div className="mt-6 flex justify-end gap-2">
          <Button ref={cancelRef} variant="outline" onClick={onCancel}>
            Cancel
          </Button>
          <Button variant="danger" onClick={onConfirm} loading={busy}>
            Delete permanently
          </Button>
        </div>
      </div>
    </div>
  );
}

export function ChatWorkspace() {
  const params = useParams<{ id?: string }>();
  const router = useRouter();
  const selectedId = params.id ?? null;
  const providers = useProviders();

  const [list, setList] = useState<Conversation[] | null>(null);
  const [query, setQuery] = useState("");
  const [current, setCurrent] = useState<Conversation | null>(null);
  const [messages, setMessages] = useState<ChatMessage[] | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [draft, setDraft] = useState("");
  const [live, setLive] = useState<Live | null>(null);
  const [orb, setOrb] = useState<OrbState>("idle");
  const [sendError, setSendError] = useState<ApiError | null>(null);
  const [announce, setAnnounce] = useState("");
  const [renaming, setRenaming] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [composing, setComposing] = useState(false); // phones: show the empty thread for a new chat
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickRef = useRef(true);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const skipLoadRef = useRef<string | null>(null);

  const refreshList = useCallback(async (q = "") => {
    try {
      setList(await conversations.list(q.trim() || undefined));
    } catch {
      setList((prev) => prev ?? []);
    }
  }, []);

  useEffect(() => {
    const t = window.setTimeout(() => void refreshList(query), query ? 250 : 0);
    return () => window.clearTimeout(t);
  }, [query, refreshList]);

  // Load the selected conversation (unless we just created it and are already streaming into it).
  useEffect(() => {
    if (!selectedId) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- reset when nothing is selected
      setCurrent(null);
      setMessages(null);
      return;
    }
    if (skipLoadRef.current === selectedId) {
      skipLoadRef.current = null;
      return;
    }
    let cancelled = false;
    setMessages(null);
    setLoadError(null);
    conversations
      .get(selectedId)
      .then((d) => {
        if (cancelled) return;
        const { messages: msgs, ...convo } = d;
        setCurrent(convo);
        setMessages(msgs);
        stickRef.current = true;
      })
      .catch((e: unknown) => !cancelled && setLoadError(e instanceof ApiError ? e : null));
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  // Keep the newest content in view unless the reader scrolled up.
  useEffect(() => {
    const el = scrollRef.current;
    if (el && stickRef.current) el.scrollTop = el.scrollHeight;
  }, [messages, live]);

  useEffect(() => {
    if (orb !== "completed") return;
    const t = window.setTimeout(() => setOrb("idle"), 1800);
    return () => window.clearTimeout(t);
  }, [orb]);

  const streaming = live !== null;

  const send = useCallback(
    async (text: string) => {
      const content = text.trim();
      if (!content || streaming) return;
      setSendError(null);
      let convo = current;
      try {
        if (!convo) {
          convo = await conversations.create({});
          skipLoadRef.current = convo.id;
          setCurrent(convo);
          setMessages([]);
          router.replace(`/conversations/${convo.id}`);
        }
      } catch (e) {
        setSendError(e instanceof ApiError ? e : null);
        return;
      }
      const optimistic: ChatMessage = {
        id: `local-${Date.now()}`,
        role: "user",
        content,
        status: "complete",
        error: null,
        model_ref: null,
        prompt_tokens: null,
        completion_tokens: null,
        cost_usd: null,
        latency_ms: null,
        tool_trace: [],
        fallback_from: null,
        created_at: new Date().toISOString(),
      };
      setMessages((m) => [...(m ?? []), optimistic]);
      setDraft("");
      stickRef.current = true;
      setLive({ text: "", model: null, tools: [], fallback: null });
      setOrb("processing");
      const controller = new AbortController();
      abortRef.current = controller;
      const convoId = convo.id;
      try {
        await streamReply(
          convoId,
          { content },
          (ev) => {
            switch (ev.event) {
              case "meta":
                setCurrent((c) => (c ? { ...c, title: ev.data.title } : c));
                setMessages((m) => (m ?? []).map((x) => (x.id === optimistic.id ? { ...x, id: ev.data.user_message_id } : x)));
                break;
              case "model":
                setLive((l) => (l ? { ...l, model: ev.data.model_ref } : l));
                break;
              case "fallback":
                setLive((l) => (l ? { ...l, model: ev.data.to, fallback: ev.data.from } : l));
                break;
              case "delta":
                setOrb("speaking");
                setLive((l) => (l ? { ...l, text: l.text + ev.data.text } : l));
                break;
              case "tool":
                setOrb(ev.data.state === "running" ? "executing" : "processing");
                setLive((l) => {
                  if (!l) return l;
                  const others = l.tools.filter((t) => t.id !== ev.data.id);
                  return { ...l, text: ev.data.state === "running" ? "" : l.text, tools: [...others, ev.data] };
                });
                break;
              case "done":
              case "error":
                setMessages((m) => [...(m ?? []), ev.data.message]);
                setLive(null);
                setOrb(ev.event === "done" ? "completed" : "error");
                setAnnounce(ev.event === "done" ? "Reply ready." : "The reply failed.");
                break;
            }
          },
          controller.signal,
        );
      } catch (e) {
        if (e instanceof DOMException && e.name === "AbortError") {
          setAnnounce("Stopped.");
          setOrb("idle");
          // The server saves what was written so far once it notices the disconnect. Poll briefly
          // until that reply exists, then show it.
          void (async () => {
            for (let attempt = 0; attempt < 15; attempt++) {
              await new Promise((r) => window.setTimeout(r, 500 + attempt * 200));
              try {
                const d = await conversations.get(convoId);
                if (d.messages.at(-1)?.role === "assistant") {
                  setMessages(d.messages);
                  return;
                }
              } catch {
                return;
              }
            }
          })();
        } else {
          setSendError(e instanceof ApiError ? e : null);
          setOrb("error");
          setMessages((m) => (m ?? []).filter((x) => x.id !== optimistic.id));
          setDraft(content);
        }
      } finally {
        setLive(null);
        abortRef.current = null;
        void refreshList(query);
        // Return focus to the composer only if the user hasn't moved on to something else.
        const active = document.activeElement;
        if (!active || active === document.body || active.closest("form")?.contains(inputRef.current)) {
          inputRef.current?.focus();
        }
      }
    },
    [current, streaming, router, refreshList, query],
  );

  const stop = () => abortRef.current?.abort();

  const lastUserText = useMemo(
    () => [...(messages ?? [])].reverse().find((m) => m.role === "user")?.content ?? "",
    [messages],
  );

  const changeModel = async (ref: string | null) => {
    if (!current) return;
    const updated = await conversations.update(current.id, { model_ref: ref });
    setCurrent(updated);
  };

  const rename = async (title: string) => {
    setRenaming(false);
    const t = title.trim();
    if (!current || !t || t === current.title) return;
    const updated = await conversations.update(current.id, { title: t.slice(0, 120) });
    setCurrent(updated);
    void refreshList(query);
  };

  const remove = async () => {
    if (!current) return;
    setDeleting(true);
    try {
      await conversations.remove(current.id);
      setConfirmDelete(false);
      setCurrent(null);
      setMessages(null);
      router.replace("/conversations");
      void refreshList(query);
    } finally {
      setDeleting(false);
    }
  };

  const showThreadOnMobile = selectedId !== null || composing;

  return (
    <div className="-mx-4 -my-4 flex h-[calc(100dvh-5.5rem)] overflow-hidden border-y border-border bg-surface/40 sm:mx-0 sm:-my-2 sm:h-[calc(100dvh-7.5rem)] sm:rounded-[var(--radius-lg)] sm:border">
      <h1 className="sr-only">Conversations</h1>
      {/* Conversation list */}
      <aside
        aria-label="Conversations"
        className={cn(
          "flex w-full flex-col border-r border-border bg-bg-elevated/40 lg:w-72 lg:shrink-0",
          showThreadOnMobile && "hidden lg:flex",
        )}
      >
        <div className="flex flex-col gap-3 border-b border-border p-3">
          <Button
            className="w-full"
            onClick={() => {
              setCurrent(null);
              setMessages(null);
              setComposing(true);
              router.push("/conversations");
              window.setTimeout(() => inputRef.current?.focus(), 50);
            }}
          >
            <MessageSquarePlus className="size-4" aria-hidden />
            New conversation
          </Button>
          <div className="relative">
            <Search className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted" aria-hidden />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search titles"
              aria-label="Search conversations"
              className="h-9 w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated pr-2 pl-8 text-sm text-ink placeholder:text-muted"
            />
          </div>
        </div>
        <nav aria-label="Conversation history" className="flex-1 overflow-y-auto p-2">
          {list === null && (
            <div className="space-y-2 p-1">
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className="h-11" />
              ))}
            </div>
          )}
          {list?.length === 0 && (
            <p className="px-3 py-6 text-center text-sm text-muted">{query ? "No matches." : "No conversations yet."}</p>
          )}
          <ul className="space-y-0.5">
            {list?.map((c) => (
              <li key={c.id}>
                <Link
                  href={`/conversations/${c.id}`}
                  aria-current={c.id === selectedId ? "page" : undefined}
                  className={cn(
                    "block rounded-[var(--radius-md)] px-3 py-2 text-sm",
                    c.id === selectedId ? "bg-accent-soft text-ink" : "text-ink-2 hover:bg-surface-hover hover:text-ink",
                  )}
                >
                  <span className="block truncate">{c.title}</span>
                  <span className="block text-[11px] text-muted">{relativeTime(c.updated_at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </aside>

      {/* Thread */}
      <section
        aria-label="Conversation"
        className={cn("flex min-w-0 flex-1 flex-col", !showThreadOnMobile && "hidden lg:flex")}
      >
        <header className="flex items-center gap-3 border-b border-border px-4 py-2.5 sm:px-6">
          {showThreadOnMobile && (
            <button
              type="button"
              className="text-muted hover:text-ink lg:hidden"
              aria-label="Back to conversations"
              onClick={() => {
                setComposing(false);
                router.push("/conversations");
              }}
            >
              <ArrowLeft className="size-5" aria-hidden />
            </button>
          )}
          <JarvisOrb state={orb} size={40} />
          <div className="min-w-0 flex-1">
            {renaming && current ? (
              <input
                autoFocus
                defaultValue={current.title}
                aria-label="Conversation title"
                maxLength={120}
                onBlur={(e) => void rename(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void rename(e.currentTarget.value);
                  if (e.key === "Escape") setRenaming(false);
                }}
                className="h-8 w-full rounded border border-border bg-bg-elevated px-2 text-sm text-ink"
              />
            ) : (
              <h2 className="truncate text-sm font-semibold text-ink">{current?.title ?? "New conversation"}</h2>
            )}
            <p className="text-[11px] text-muted" aria-live="polite">
              {ORB_LABELS[orb]}
              {live?.model ? ` · ${formatModel(live.model)}` : ""}
            </p>
          </div>
          {current && !renaming && (
            <>
              <Button variant="ghost" className="h-8 px-2" onClick={() => setRenaming(true)} aria-label="Rename conversation">
                <Pencil className="size-4" aria-hidden />
              </Button>
              <Button
                variant="ghost"
                className="h-8 px-2"
                onClick={() => setConfirmDelete(true)}
                aria-label="Delete conversation"
                disabled={streaming}
              >
                <Trash2 className="size-4" aria-hidden />
              </Button>
            </>
          )}
        </header>

        <div
          ref={scrollRef}
          onScroll={(e) => {
            const el = e.currentTarget;
            stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
          }}
          className="flex-1 overflow-y-auto px-4 py-6 sm:px-6"
        >
          <div className="mx-auto flex max-w-3xl flex-col gap-6">
            {loadError && <Alert requestId={loadError.requestId}>{loadError.message}</Alert>}
            {selectedId && messages === null && !loadError && (
              <div className="space-y-4">
                <Skeleton className="ml-auto h-10 w-1/2" />
                <Skeleton className="h-24" />
              </div>
            )}
            {!selectedId && (messages === null || messages.length === 0) && !live && (
              <div className="flex flex-col items-center gap-4 py-12 text-center">
                <JarvisOrb state="idle" size={120} />
                <p className="text-lg font-medium text-ink">How can I help?</p>
                <p className="max-w-md text-sm text-muted">
                  Replies come from{" "}
                  {providers?.some((p) => p.local && p.reachable) ? "your local model by default" : "the models you have set up"}.
                  Nothing you type leaves this machine unless you pick a cloud model.
                </p>
              </div>
            )}
            {messages?.map((m, i) => (
              <MessageView
                key={m.id}
                m={m}
                onRetry={m.status === "error" && i === messages.length - 1 ? () => void send(lastUserText) : undefined}
              />
            ))}
            {live && (
              <div className="flex flex-col gap-2" aria-busy="true">
                {live.fallback && (
                  <p className="text-xs text-warning">{formatModel(live.fallback)} was unavailable; trying the next model.</p>
                )}
                {live.tools.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {live.tools.map((t) => (
                      <Badge key={t.id} tone={t.state === "error" ? "danger" : t.state === "running" ? "accent" : "neutral"}>
                        <Wrench className="size-3" aria-hidden /> {toolLabel(t.name)}
                        {t.state === "running" ? "…" : ""}
                      </Badge>
                    ))}
                  </div>
                )}
                {live.text ? (
                  <Markdown text={live.text + " ▍"} />
                ) : (
                  <p className="text-sm text-muted">Thinking…</p>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="border-t border-border px-4 py-3 sm:px-6">
          <form
            className="mx-auto max-w-3xl"
            onSubmit={(e) => {
              e.preventDefault();
              void send(draft);
            }}
          >
            {sendError && (
              <div className="mb-2">
                <Alert requestId={sendError.requestId}>{sendError.message}</Alert>
              </div>
            )}
            <div className="flex items-end gap-2 rounded-[var(--radius-lg)] border border-border bg-surface px-3 py-2 focus-within:border-accent">
              <label htmlFor="composer" className="sr-only">
                Message JARVIS
              </label>
              <textarea
                id="composer"
                ref={inputRef}
                value={draft}
                rows={1}
                maxLength={20000}
                placeholder="Message JARVIS…"
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    void send(draft);
                  }
                }}
                className="max-h-48 min-h-[2.25rem] flex-1 resize-none bg-transparent py-1.5 text-[15px] text-ink outline-none placeholder:text-muted"
                style={{ fieldSizing: "content" } as React.CSSProperties}
              />
              {streaming ? (
                <Button type="button" variant="outline" className="h-9 px-3" onClick={stop} aria-label="Stop reply">
                  <Square className="size-3.5 fill-current" aria-hidden />
                </Button>
              ) : (
                <Button type="submit" className="h-9 px-3" disabled={!draft.trim()} aria-label="Send message">
                  <ArrowUp className="size-4" aria-hidden />
                </Button>
              )}
            </div>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <ModelPicker
                providers={providers}
                value={current?.model_ref ?? null}
                onChange={(ref) => void changeModel(ref)}
                disabled={!current || streaming}
              />
              <p className="text-[11px] text-muted">Enter to send · Shift+Enter for a new line</p>
            </div>
          </form>
        </div>
      </section>

      <div role="status" aria-live="polite" className="sr-only">
        {announce}
      </div>
      {confirmDelete && current && (
        <ConfirmDelete
          title={current.title}
          count={messages?.length ?? 0}
          busy={deleting}
          onCancel={() => setConfirmDelete(false)}
          onConfirm={() => void remove()}
        />
      )}
    </div>
  );
}
