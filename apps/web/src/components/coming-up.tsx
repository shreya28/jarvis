import type { ReactNode } from "react";
import { Badge, PageHeader } from "@/components/ui";

/** Honest placeholder page for a capability whose phase has not landed yet. No inert controls. */
export function ComingUp({
  title,
  description,
  phase,
  icon,
  points,
}: {
  title: string;
  description: string;
  phase: number;
  icon: ReactNode;
  points: string[];
}) {
  return (
    <>
      <PageHeader title={title} description={description} />
      <section className="rounded-[var(--radius-lg)] border border-dashed border-border-strong p-8">
        <div className="flex flex-wrap items-center gap-3">
          <span className="grid size-10 place-items-center rounded-[var(--radius-md)] border border-border bg-surface text-accent">
            {icon}
          </span>
          <div>
            <p className="font-medium text-ink">Not available yet</p>
            <p className="text-sm text-muted">This area switches on when its phase passes its tests.</p>
          </div>
          <Badge className="ml-auto">Phase {phase}</Badge>
        </div>
        <h2 className="mt-6 text-xs font-semibold tracking-wider text-muted uppercase">What it will do</h2>
        <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm text-ink-2 marker:text-muted">
          {points.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      </section>
    </>
  );
}
