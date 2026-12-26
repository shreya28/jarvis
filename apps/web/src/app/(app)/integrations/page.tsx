"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { CircleDashed, Lock, PlugZap } from "lucide-react";
import { providerState } from "@/components/settings/models-section";
import { Badge, PageHeader } from "@/components/ui";
import { INTEGRATIONS } from "@/lib/capabilities";
import { llm, type ProviderStatus } from "@/lib/chat";

export default function IntegrationsPage() {
  const [providers, setProviders] = useState<ProviderStatus[] | null>(null);
  useEffect(() => {
    llm.providers().then(setProviders).catch(() => setProviders([]));
  }, []);
  const statusFor = (id: string) => providers?.find((p) => p.id === id);
  return (
    <>
      <PageHeader
        title="Integrations"
        description="Services JARVIS can connect to, and what each one needs from you. Model providers show their live status; other integrations are switched on in their phase, only with your consent."
      />
      <ul className="grid gap-4 md:grid-cols-2">
        {INTEGRATIONS.map((i) => (
          <li
            key={i.id}
            className="flex flex-col gap-3 rounded-[var(--radius-lg)] border border-border bg-surface/70 p-5"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <span className="grid size-9 place-items-center rounded-[var(--radius-md)] border border-border bg-bg-elevated text-muted">
                  {i.status === "blocked" ? <Lock className="size-4" aria-hidden /> : <PlugZap className="size-4" aria-hidden />}
                </span>
                <h2 className="font-medium text-ink">{i.name}</h2>
              </div>
              {i.status === "provider" ? (
                (() => {
                  const p = statusFor(i.id);
                  if (!p) return <Badge>Checking…</Badge>;
                  const s = providerState(p);
                  return <Badge tone={s.tone === "ok" ? "success" : s.tone === "bad" ? "danger" : "neutral"}>{s.label}</Badge>;
                })()
              ) : i.status === "built" && i.href ? (
                <Link href={i.href} className="text-xs font-medium text-accent hover:underline">
                  Set up →
                </Link>
              ) : i.status === "blocked" ? (
                <Badge tone="warning">
                  <CircleDashed className="size-3" aria-hidden /> Blocked
                </Badge>
              ) : (
                <Badge>Not connected · Phase {i.phase}</Badge>
              )}
            </div>
            <p className="text-sm text-ink-2">{i.description}</p>
            <p className="mt-auto text-xs text-muted">
              <span className="font-medium text-ink-2">Needs:</span> {i.requires}
            </p>
          </li>
        ))}
      </ul>
    </>
  );
}
