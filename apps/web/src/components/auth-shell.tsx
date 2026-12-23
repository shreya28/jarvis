import type { ReactNode } from "react";
import { Wordmark } from "@/components/brand";
import { Panel } from "@/components/ui";

export function AuthShell({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center px-5 py-12">
      <div className="w-full max-w-[400px]">
        <div className="mb-8 flex justify-center">
          <Wordmark />
        </div>
        <Panel className="p-7">
          <h1 className="font-[family-name:var(--font-display)] text-xl font-semibold tracking-tight text-ink">
            {title}
          </h1>
          <p className="mt-1.5 mb-6 text-sm text-muted">{subtitle}</p>
          {children}
        </Panel>
      </div>
    </main>
  );
}
