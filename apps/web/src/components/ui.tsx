"use client";

import { forwardRef, useId, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode } from "react";
import { Loader2 } from "lucide-react";
import { cn } from "@/lib/cn";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "ghost" | "outline";
  loading?: boolean;
};

export function Button({ variant = "primary", loading, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cn(
        "inline-flex h-10 items-center justify-center gap-2 rounded-[var(--radius-md)] px-4 text-sm font-medium",
        "transition-[background-color,border-color,color,box-shadow] duration-200 ease-[var(--ease-out-expo)]",
        "disabled:cursor-not-allowed disabled:opacity-60",
        variant === "primary" &&
          "bg-accent text-accent-ink shadow-[0_0_0_1px_var(--glow),0_8px_24px_-12px_var(--glow)] hover:brightness-110",
        variant === "outline" && "border border-border-strong text-ink hover:bg-surface-hover",
        variant === "ghost" && "text-ink-2 hover:bg-surface-hover hover:text-ink",
        className,
      )}
    >
      {loading && <Loader2 className="size-4 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

type FieldProps = InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; error?: string };

export const TextField = forwardRef<HTMLInputElement, FieldProps>(function TextField(
  { label, hint, error, className, id, ...rest },
  ref,
) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const hintId = `${inputId}-hint`;
  const errorId = `${inputId}-error`;
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={inputId} className="text-[13px] font-medium text-ink-2">
        {label}
      </label>
      <input
        ref={ref}
        id={inputId}
        aria-invalid={error ? true : undefined}
        aria-describedby={[hint ? hintId : null, error ? errorId : null].filter(Boolean).join(" ") || undefined}
        className={cn(
          "h-11 rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3.5 text-[15px] text-ink",
          "placeholder:text-muted transition-colors duration-200 hover:border-border-strong",
          "focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft",
          error && "border-danger",
          className,
        )}
        {...rest}
      />
      {hint && !error && (
        <p id={hintId} className="text-xs text-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} className="text-xs text-danger">
          {error}
        </p>
      )}
    </div>
  );
});

export function Alert({ children, requestId }: { children: ReactNode; requestId?: string | null }) {
  return (
    <div
      role="alert"
      className="rounded-[var(--radius-md)] border border-danger/40 bg-danger/10 px-3.5 py-2.5 text-sm text-ink"
    >
      {children}
      {requestId && <span className="mt-1 block font-mono text-[11px] text-muted">Ref {requestId}</span>}
    </div>
  );
}

export function Panel({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <section
      className={cn(
        "rounded-[var(--radius-lg)] border border-border bg-surface/80 p-6 backdrop-blur-sm",
        "shadow-[0_1px_0_0_rgba(255,255,255,0.03)_inset,0_24px_48px_-32px_rgba(0,0,0,0.6)]",
        className,
      )}
    >
      {children}
    </section>
  );
}
