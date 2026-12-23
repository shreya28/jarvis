"use client";

import { CircleDashed, Lock, PlugZap } from "lucide-react";
import { Badge, PageHeader } from "@/components/ui";
import { INTEGRATIONS } from "@/lib/capabilities";

export default function IntegrationsPage() {
  return (
    <>
      <PageHeader
        title="Integrations"
        description="Services JARVIS can connect to, and what each one needs from you. Nothing here is connected yet; each integration is switched on in its phase, only with your consent."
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
              {i.status === "blocked" ? (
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
