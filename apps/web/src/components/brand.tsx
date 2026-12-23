import { cn } from "@/lib/cn";

/** JARVIS mark: concentric rings with a luminous core. Decorative; the wordmark carries the name. */
export function JarvisMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 40 40" className={cn("size-8", className)} aria-hidden focusable="false">
      <defs>
        <radialGradient id="jarvis-core" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="var(--accent)" stopOpacity="1" />
          <stop offset="70%" stopColor="var(--accent-2)" stopOpacity="0.55" />
          <stop offset="100%" stopColor="var(--accent-2)" stopOpacity="0" />
        </radialGradient>
      </defs>
      <circle cx="20" cy="20" r="18" fill="none" stroke="var(--border-strong)" strokeWidth="1" />
      <circle
        cx="20"
        cy="20"
        r="13"
        fill="none"
        stroke="var(--accent)"
        strokeOpacity="0.7"
        strokeWidth="1.25"
        strokeDasharray="56 26"
        strokeLinecap="round"
      />
      <circle cx="20" cy="20" r="7.5" fill="url(#jarvis-core)" />
      <circle cx="20" cy="20" r="2.5" fill="var(--accent)" />
    </svg>
  );
}

export function Wordmark({ className }: { className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <JarvisMark />
      <span className="font-[family-name:var(--font-display)] text-[15px] font-semibold tracking-[0.32em] text-ink">
        JARVIS
      </span>
    </span>
  );
}
