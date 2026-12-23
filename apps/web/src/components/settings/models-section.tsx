"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, CircleDashed, XCircle } from "lucide-react";
import { ModelPicker } from "@/components/chat/model-picker";
import { Button, Skeleton } from "@/components/ui";
import { formatModel, llm, type ProviderStatus, type UsageRow } from "@/lib/chat";

type Value = { default_model: string | null; fallback_models: string[] };

export function providerState(p: ProviderStatus): { label: string; tone: "ok" | "off" | "bad" } {
  if (!p.configured) return { label: "Not configured", tone: "off" };
  if (p.reachable === false) return { label: "Not reachable", tone: "bad" };
  if (p.models.length === 0) return { label: "No chat models", tone: "bad" };
  return { label: `${p.models.length} model${p.models.length === 1 ? "" : "s"} available`, tone: "ok" };
}

export function ProviderList({ providers }: { providers: ProviderStatus[] | null }) {
  if (!providers) return <Skeleton className="h-24" />;
  return (
    <ul className="divide-y divide-border rounded-[var(--radius-md)] border border-border">
      {providers.map((p) => {
        const s = providerState(p);
        const Icon = s.tone === "ok" ? CheckCircle2 : s.tone === "bad" ? XCircle : CircleDashed;
        return (
          <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
            <span className="text-ink">
              {p.name} {p.local && <span className="text-xs text-muted">(on this machine)</span>}
            </span>
            <span
              className={
                s.tone === "ok" ? "flex items-center gap-1 text-success" : s.tone === "bad" ? "flex items-center gap-1 text-danger" : "flex items-center gap-1 text-muted"
              }
            >
              <Icon className="size-3.5" aria-hidden /> {s.label}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function UsageTable({ rows }: { rows: UsageRow[] }) {
  if (!rows.length) return <p className="text-sm text-muted">No replies yet.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <caption className="sr-only">Token use by model</caption>
        <thead>
          <tr className="text-left text-xs text-muted">
            <th scope="col" className="py-1 pr-3 font-medium">Model</th>
            <th scope="col" className="py-1 pr-3 text-right font-medium">Replies</th>
            <th scope="col" className="py-1 pr-3 text-right font-medium">Tokens in / out</th>
            <th scope="col" className="py-1 text-right font-medium">Cost</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.model_ref} className="border-t border-border">
              <td className="py-1.5 pr-3 text-ink">{formatModel(r.model_ref)}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums">{r.replies.toLocaleString("en-IN")}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums">
                {r.prompt_tokens.toLocaleString("en-IN")} / {r.completion_tokens.toLocaleString("en-IN")}
              </td>
              <td className="py-1.5 text-right tabular-nums">
                {r.cost_usd == null ? "unknown" : `$${r.cost_usd.toFixed(4)}`}
                {r.cost_usd != null && !r.cost_complete && <span className="text-muted"> (partial)</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-xs text-muted">
        Costs are shown only when the provider reports them or you set prices in JARVIS_MODEL_PRICES. Local models are free.
      </p>
    </div>
  );
}

export function ModelsSection({ value, saving, onSave }: { value: Value; saving: boolean; onSave: (v: Value) => void }) {
  const [providers, setProviders] = useState<ProviderStatus[] | null>(null);
  const [usage, setUsage] = useState<UsageRow[] | null>(null);
  const [draft, setDraft] = useState<Value>(value);

  useEffect(() => {
    llm.providers().then(setProviders).catch(() => setProviders([]));
    llm.usage().then(setUsage).catch(() => setUsage([]));
  }, []);

  const setFallback = (i: number, ref: string | null) => {
    const next = [...draft.fallback_models];
    if (ref) next[i] = ref;
    else next.splice(i, 1);
    setDraft({ ...draft, fallback_models: next.filter(Boolean).slice(0, 3) });
  };

  const dirty = JSON.stringify(draft) !== JSON.stringify(value);

  return (
    <div className="flex flex-col gap-5">
      <div>
        <h3 className="mb-2 text-sm font-medium text-ink">Providers</h3>
        <ProviderList providers={providers} />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <p className="mb-1 text-sm font-medium text-ink">Default model</p>
          <ModelPicker label="Default model" providers={providers} value={draft.default_model} onChange={(ref) => setDraft({ ...draft, default_model: ref })} />
        </div>
        <div>
          <p className="mb-1 text-sm font-medium text-ink">Fallbacks, in order</p>
          <div className="flex flex-col gap-2">
            {[...draft.fallback_models, null].slice(0, 3).map((ref, i) => (
              <ModelPicker key={i} label={`Fallback ${i + 1}`} emptyLabel="None" providers={providers} value={ref} onChange={(r) => setFallback(i, r)} />
            ))}
          </div>
          <p className="mt-1 text-xs text-muted">
            If every choice fails, JARVIS tries your first local model.
          </p>
        </div>
      </div>
      <div>
        <Button variant="outline" disabled={!dirty} loading={saving} onClick={() => onSave(draft)}>
          Save model choices
        </Button>
      </div>
      <div>
        <h3 className="mb-2 text-sm font-medium text-ink">Usage</h3>
        {usage ? <UsageTable rows={usage} /> : <Skeleton className="h-16" />}
      </div>
    </div>
  );
}
