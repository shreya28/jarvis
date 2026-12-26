"use client";

import dynamic from "next/dynamic";
import { useEffect, useId, useRef, useState } from "react";
import { GitMerge } from "lucide-react";
import { Button } from "@/components/ui";
import { actorLabel, type EditConflict } from "@/lib/workspace";

const CodeEditor = dynamic(() => import("@/components/workspace/code-editor"), { ssr: false });

/**
 * Shown when a save finds the file changed since it was opened (by an agent, a command, another tab or an
 * editor outside JARVIS). Offers the three-way merge to review and edit; nothing is overwritten silently.
 */
export function ConflictDialog({
  conflict,
  language,
  busy,
  onSaveMerged,
  onTakeTheirs,
  onCancel,
}: {
  conflict: EditConflict;
  language: string;
  busy: boolean;
  onSaveMerged: (text: string) => void;
  onTakeTheirs: () => void;
  onCancel: () => void;
}) {
  const id = useId();
  const [text, setText] = useState(conflict.merged);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const markers = /^<{7} |^={7}$|^>{7} /m.test(text);

  useEffect(() => {
    cancelRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onCancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/55 px-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-t`}
        aria-describedby={`${id}-d`}
        className="flex max-h-[90vh] w-full max-w-3xl flex-col rounded-[var(--radius-lg)] border border-border-strong bg-surface p-6 shadow-2xl"
      >
        <h2 id={`${id}-t`} className="flex items-center gap-2 text-lg font-semibold text-ink">
          <GitMerge className="size-5 text-accent" aria-hidden /> {conflict.path} changed while you were editing
        </h2>
        <p id={`${id}-d`} className="mt-1 text-sm text-ink-2">
          {actorLabel(conflict.changed_by)} saved version {conflict.current_version}.{" "}
          {conflict.conflicts === 0
            ? "Your changes and theirs touch different lines, so JARVIS combined them below. Check it, then save."
            : `${conflict.conflicts} place${conflict.conflicts === 1 ? "" : "s"} changed on both sides; they are marked with <<<<<<< and >>>>>>> below. Edit them to what you want, then save.`}
        </p>
        <div className="mt-4 min-h-64 flex-1 overflow-hidden rounded-[var(--radius-md)] border border-border">
          <CodeEditor value={text} language={language} onChange={setText} onSave={() => !markers && onSaveMerged(text)} label="Merged text" />
        </div>
        {markers && <p className="mt-2 text-xs text-warning">Conflict markers are still in the text.</p>}
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <Button ref={cancelRef} variant="outline" onClick={onCancel}>
            Keep editing
          </Button>
          <Button variant="ghost" onClick={onTakeTheirs}>
            Discard mine, use theirs
          </Button>
          <Button onClick={() => onSaveMerged(text)} loading={busy} disabled={markers}>
            Save merged version
          </Button>
        </div>
      </div>
    </div>
  );
}
