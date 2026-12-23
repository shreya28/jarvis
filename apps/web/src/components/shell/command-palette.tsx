"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { CornerDownLeft, LogOut, Moon, Search, Sun } from "lucide-react";
import { motion } from "motion/react";
import { NAV_ALL } from "@/components/shell/nav";
import { useAuth } from "@/lib/auth-context";
import { cn } from "@/lib/cn";
import { useReducedMotion } from "@/lib/motion-prefs";
import { useTheme } from "@/lib/theme";

type Command = { id: string; label: string; hint: string; keywords: string; run: () => void; icon: React.ReactNode };

export function useCommandPaletteHotkey(open: () => void) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        open();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
}

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const { theme, toggle } = useTheme();
  const { signOut } = useAuth();
  const reduced = useReducedMotion();
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const restoreFocus = useRef<HTMLElement | null>(null);
  const listId = useId();

  const commands = useMemo<Command[]>(() => {
    const nav: Command[] = NAV_ALL.map((n) => {
      const Icon = n.icon;
      return {
        id: `nav:${n.href}`,
        label: n.label,
        hint: n.description,
        keywords: `${n.label} ${n.description} ${n.keywords ?? ""}`.toLowerCase(),
        run: () => router.push(n.href),
        icon: <Icon className="size-4" aria-hidden />,
      };
    });
    return [
      ...nav,
      {
        id: "theme",
        label: theme === "dark" ? "Switch to light theme" : "Switch to dark theme",
        hint: "Appearance",
        keywords: "theme dark light appearance",
        run: toggle,
        icon: theme === "dark" ? <Sun className="size-4" aria-hidden /> : <Moon className="size-4" aria-hidden />,
      },
      {
        id: "signout",
        label: "Sign out",
        hint: "End this session",
        keywords: "sign out log out logout",
        run: () => void signOut(),
        icon: <LogOut className="size-4" aria-hidden />,
      },
    ];
  }, [router, theme, toggle, signOut]);

  const results = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands;
    // Label matches rank above description/keyword matches.
    const score = (c: Command) => {
      const label = c.label.toLowerCase();
      if (label.startsWith(q)) return 0;
      if (label.includes(q)) return 1;
      return 2;
    };
    return commands
      .filter((c) => q.split(/\s+/).every((part) => c.keywords.includes(part)))
      .map((c, i) => ({ c, i, s: score(c) }))
      .sort((a, b) => a.s - b.s || a.i - b.i)
      .map((x) => x.c);
  }, [commands, query]);

  useEffect(() => {
    if (open) {
      restoreFocus.current = document.activeElement as HTMLElement | null;
      // eslint-disable-next-line react-hooks/set-state-in-effect -- reset when reopened
      setQuery("");
      setIndex(0);
      requestAnimationFrame(() => inputRef.current?.focus());
    } else {
      restoreFocus.current?.focus?.();
    }
  }, [open]);

  const execute = useCallback(
    (cmd: Command | undefined) => {
      if (!cmd) return;
      onClose();
      cmd.run();
    },
    [onClose],
  );

  // Listen on the window while open, so keys work even before focus reaches the input.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setIndex((i) => Math.min(results.length - 1, i + 1));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setIndex((i) => Math.max(0, i - 1));
      } else if (e.key === "Enter") {
        e.preventDefault();
        execute(results[index]);
      } else if (e.key === "Tab") {
        e.preventDefault(); // keep focus inside the dialog
        inputRef.current?.focus();
      } else if (
        e.key.length === 1 &&
        !e.ctrlKey &&
        !e.metaKey &&
        !e.altKey &&
        document.activeElement !== inputRef.current
      ) {
        // Typed before focus reached the input (fast typists, right after Ctrl+K): keep the character.
        e.preventDefault();
        setQuery((q) => q + e.key);
        setIndex(0);
        inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, results, index, execute, onClose]);

  return (
    <>
      {open && (
        <div className="fixed inset-0 z-50 flex items-start justify-center px-4 pt-[12vh]">
          <motion.div
            className="absolute inset-0 bg-black/55 backdrop-blur-[2px]"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: reduced ? 0 : 0.15 }}
            onClick={onClose}
            aria-hidden
          />
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label="Command palette"
            className="relative w-full max-w-xl overflow-hidden rounded-[var(--radius-lg)] border border-border-strong bg-surface shadow-[0_30px_80px_-20px_rgba(0,0,0,0.7)]"
            initial={{ opacity: 0, y: reduced ? 0 : -8, scale: reduced ? 1 : 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={{ duration: reduced ? 0 : 0.18, ease: [0.16, 1, 0.3, 1] }}
          >
            <div className="flex items-center gap-3 border-b border-border px-4">
              <Search className="size-4 text-muted" aria-hidden />
              <input
                ref={inputRef}
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setIndex(0);
                }}
                placeholder="Search pages and actions…"
                aria-label="Search commands"
                role="combobox"
                aria-expanded="true"
                aria-controls={listId}
                aria-activedescendant={results[index] ? `${listId}-${results[index].id}` : undefined}
                className="h-12 flex-1 bg-transparent text-[15px] text-ink outline-none placeholder:text-muted"
              />
              <kbd className="rounded border border-border px-1.5 py-0.5 font-mono text-[10px] text-muted">Esc</kbd>
            </div>
            <ul id={listId} role="listbox" aria-label="Commands" className="max-h-[50vh] overflow-y-auto p-2">
              {results.length === 0 && <li className="px-3 py-6 text-center text-sm text-muted">No matches.</li>}
              {results.map((cmd, i) => (
                <li
                  key={cmd.id}
                  id={`${listId}-${cmd.id}`}
                  role="option"
                  aria-selected={i === index}
                  onMouseEnter={() => setIndex(i)}
                  onClick={() => execute(cmd)}
                  className={cn(
                    "flex cursor-pointer items-center gap-3 rounded-[var(--radius-md)] px-3 py-2.5 text-sm",
                    i === index ? "bg-accent-soft text-ink" : "text-ink-2",
                  )}
                >
                  <span className={i === index ? "text-accent" : "text-muted"}>{cmd.icon}</span>
                  <span className="flex-1">
                    {cmd.label}
                    <span className="ml-2 text-xs text-muted">{cmd.hint}</span>
                  </span>
                  {i === index && <CornerDownLeft className="size-3.5 text-muted" aria-hidden />}
                </li>
              ))}
            </ul>
          </motion.div>
        </div>
      )}
    </>
  );
}
