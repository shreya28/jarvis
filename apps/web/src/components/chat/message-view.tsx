"use client";

import { useState } from "react";
import { AlertTriangle, Check, Copy, RotateCcw, Shuffle, Wrench } from "lucide-react";
import { Markdown } from "@/components/chat/markdown";
import { Badge } from "@/components/ui";
import { formatModel, type ChatMessage } from "@/lib/chat";
import { cn } from "@/lib/cn";

const TOOL_LABELS: Record<string, string> = {
  get_current_time: "Checked the time",
  get_recent_activity: "Looked at recent activity",
  get_unread_notifications: "Checked notifications",
};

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
