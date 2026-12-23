"use client";

import { useId } from "react";
import type { ProviderStatus } from "@/lib/chat";

/** Native select: fully keyboard and screen-reader accessible. Unusable providers are shown, disabled, with why. */
export function ModelPicker({
  providers,
  value,
  onChange,
  disabled,
  label = "Model",
  emptyLabel = "Automatic (best available)",
}: {
  label?: string;
  emptyLabel?: string;
  providers: ProviderStatus[] | null;
  value: string | null;
  onChange: (ref: string | null) => void;
  disabled?: boolean;
}) {
  const id = useId();
  const known = new Set((providers ?? []).flatMap((p) => p.models.map((m) => `${p.id}:${m}`)));
  return (
    <div className="flex items-center gap-2">
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <select
        id={id}
        value={value ?? ""}
        disabled={disabled || providers === null}
        onChange={(e) => onChange(e.target.value || null)}
        className="h-8 max-w-[15rem] truncate rounded-[var(--radius-md)] border border-border bg-bg-elevated px-2 text-xs text-ink-2 hover:border-border-strong disabled:opacity-60"
      >
        <option value="">{emptyLabel}</option>
        {value && !known.has(value) && <option value={value}>{value} (unavailable)</option>}
        {(providers ?? []).map((p) =>
          p.models.length ? (
            <optgroup key={p.id} label={p.name}>
              {p.models.map((m) => (
                <option key={m} value={`${p.id}:${m}`}>
                  {m}
                </option>
              ))}
            </optgroup>
          ) : (
            <option key={p.id} disabled value={`__${p.id}`}>
              {p.name} —{" "}
              {!p.configured ? `add ${p.id.toUpperCase()}_API_KEY to .env` : p.reachable === false ? "not reachable" : "no models"}
            </option>
          ),
        )}
      </select>
    </div>
  );
}
