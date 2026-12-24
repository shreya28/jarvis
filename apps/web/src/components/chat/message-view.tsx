"use client";

import Link from "next/link";
import { useState } from "react";
import { AlertTriangle, Brain, Check, ChevronDown, Copy, RotateCcw, Shuffle, Wrench } from "lucide-react";
import { Markdown } from "@/components/chat/markdown";
import { Badge } from "@/components/ui";
import { formatModel, type ChatMessage, type MemoryRef } from "@/lib/chat";
import { cn } from "@/lib/cn";

const TOOL_LABELS: Record<string, string> = {
  get_current_time: "Checked the time",
  get_recent_activity: "Looked at recent activity",
  get_unread_notifications: "Checked notifications",
  search_memory: "Searched memory",
  find_procedure: "Looked up a procedure",
};

/** Which memories JARVIS was given for a reply, so the owner can always see what it used. */
export function MemoryRefs({ refs }: { refs: MemoryRef[] }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="text-xs">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 rounded-full border border-border px-2 py-0.5 text-muted hover:border-border-strong hover:text-ink-2"
      >
        <Brain className="size-3" aria-hidden />
        Used {refs.length} {refs.length === 1 ? "memory" : "memories"}
        <ChevronDown className={cn("size-3 transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <ul className="mt-2 flex flex-col gap-1 border-l border-border pl-3">
          {refs.map((r) => (
            <li key={r.id} className="text-ink-2">
              <span className="font-medium text-ink">{r.subject}</span>: {r.content}
            </li>
          ))}
          <li>
            <Link href="/memory" className="text-accent hover:underline">
              Manage memories
            </Link>
          </li>
        </ul>
      )}
    </div>
  );
}

export function toolLabel(name: string): string {
  return TOOL_LABELS[name] ?? name.replace(/_/g, " ");
}

function Meta({ m }: { m: ChatMessage }) {
  const parts: string[] = [formatModel(m.model_ref)];
  if (m.prompt_tokens != null && m.completion_tokens != null)
    parts.push(`${m.prompt_tokens.toLocaleString("en-IN")} in / ${m.completion_tokens.toLocaleString("en-IN")} out`);
  if (m.latency_ms != null) parts.push(`${(m.latency_ms / 1000).toFixed(1)} s`);
  parts.push(m.cost_usd == null ? "cost unknown" : m.cost_usd === 0 ? "free (local)" : `$${m.cost_usd.toFixed(5)}`);
  return <p className="text-[11px] text-muted">{parts.join(" · ")}</p>;
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1500);
        });
      }}
      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-muted hover:bg-surface-hover hover:text-ink"
      aria-label={copied ? "Copied" : "Copy reply"}
    >
      {copied ? <Check className="size-3" aria-hidden /> : <Copy className="size-3" aria-hidden />}
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

export function MessageView({ m, onRetry }: { m: ChatMessage; onRetry?: () => void }) {
  if (m.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-[var(--radius-lg)] rounded-br-sm bg-accent-soft px-4 py-2.5 text-[15px] whitespace-pre-wrap text-ink">
          <span className="sr-only">You said: </span>
          {m.content}
        </div>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      <span className="sr-only">JARVIS replied:</span>
      {m.fallback_from && (
        <p className="flex items-center gap-1.5 text-xs text-warning">
          <Shuffle className="size-3.5" aria-hidden />
          {formatModel(m.fallback_from)} was unavailable, so another model answered.
        </p>
      )}
      {m.memory_refs && m.memory_refs.length > 0 && <MemoryRefs refs={m.memory_refs} />}
      {m.tool_trace.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {m.tool_trace.map((t) => (
            <Badge key={t.id} tone={t.ok ? "neutral" : "danger"}>
              <Wrench className="size-3" aria-hidden /> {toolLabel(t.name)}
            </Badge>
          ))}
        </div>
      )}
      {m.content && <Markdown text={m.content} />}
      {m.status === "error" && (
        <div
          role="alert"
          className={cn(
            "flex flex-wrap items-center gap-3 rounded-[var(--radius-md)] border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-ink",
          )}
        >
          <AlertTriangle className="size-4 text-danger" aria-hidden />
          <span className="flex-1">{m.error ?? "The reply failed."}</span>
          {onRetry && (
            <button type="button" onClick={onRetry} className="inline-flex items-center gap-1 text-xs text-accent hover:underline">
              <RotateCcw className="size-3" aria-hidden /> Try again
            </button>
          )}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {m.status === "complete" && <Meta m={m} />}
        {m.content && <CopyButton text={m.content} />}
      </div>
    </div>
  );
}
