"use client";

import { useRef, useState, type ReactNode } from "react";
import { Download, Upload } from "lucide-react";
import { Alert, Button, ConfirmDialog, Panel, Skeleton, Switch, TextField } from "@/components/ui";
import { ApiError, FORGET_ALL_PHRASE, memory, settings, type ImportResult, type UserSettings } from "@/lib/api";
import { useAsync } from "@/lib/use-async";

const MIN_PASSPHRASE = 12;

function count(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

function errorOf(err: unknown): ApiError | null {
  return err instanceof ApiError ? err : null;
}

function LearningSwitches() {
  const prefs = useAsync(() => settings.get(), []);
  const [error, setError] = useState<ApiError | null>(null);
  if (prefs.status === "loading") return <Skeleton className="h-24" />;
  if (prefs.status === "error") return <Alert>{prefs.error.problem.detail}</Alert>;
  const save = async (changes: Partial<UserSettings>) => {
    setError(null);
    try {
      prefs.setData(await settings.patch(changes));
    } catch (err) {
      setError(errorOf(err));
    }
  };
  return (
    <div className="flex flex-col gap-5">
      <Switch
        label="Use memory in replies"
        description="Give JARVIS the memories relevant to each message. Each reply shows which ones it used."
        checked={prefs.data.use_memory}
        onChange={(v) => void save({ use_memory: v })}
      />
      <Switch
        label="Learn from conversations"
        description="After a reply, JARVIS reads your message (never its own) and saves lasting facts about you. Sensitive data such as PINs and account numbers is always refused."
        checked={prefs.data.learn_from_conversations}
        onChange={(v) => void save({ learn_from_conversations: v })}
      />
      {error && <Alert requestId={error.problem.request_id}>{error.problem.detail}</Alert>}
    </div>
  );
}

function ExportForm() {
  const [passphrase, setPassphrase] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const mismatch = confirm.length > 0 && confirm !== passphrase;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      const { blob, filename } = await memory.exportFile(passphrase);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setDone(filename);
      setPassphrase("");
      setConfirm("");
    } catch (err) {
      setError(errorOf(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" aria-label="Export memories">
      <TextField
        label="Passphrase"
        type="password"
        autoComplete="new-password"
        value={passphrase}
        onChange={(e) => setPassphrase(e.target.value)}
        minLength={MIN_PASSPHRASE}
        required
        hint={`At least ${MIN_PASSPHRASE} characters. Without it the file cannot be opened, by anyone, including you.`}
      />
      <TextField
        label="Repeat passphrase"
        type="password"
        autoComplete="new-password"
        value={confirm}
        onChange={(e) => setConfirm(e.target.value)}
        required
        error={mismatch ? "The passphrases don’t match." : undefined}
      />
      {error && <Alert requestId={error.problem.request_id}>{error.problem.detail}</Alert>}
      {done && (
        <p role="status" className="text-sm text-success">
          Saved {done}. Keep it somewhere safe, away from this computer.
        </p>
      )}
      <div>
        <Button type="submit" loading={busy} disabled={passphrase.length < MIN_PASSPHRASE || confirm !== passphrase}>
          <Download className="size-4" aria-hidden /> Download encrypted file
        </Button>
      </div>
    </form>
  );
}

function ImportForm({ onImported }: { onImported: () => void }) {
  const fileRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [passphrase, setPassphrase] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await memory.importFile(file, passphrase));
      setPassphrase("");
      onImported();
    } catch (err) {
      setError(errorOf(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" aria-label="Import memories">
      <div className="flex flex-col gap-1.5">
        <label htmlFor="memory-file" className="text-[13px] font-medium text-ink-2">
          Memory file (.jmem)
        </label>
        <input
          id="memory-file"
          ref={fileRef}
          type="file"
          accept=".jmem,application/octet-stream"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          className="text-sm text-ink-2 file:mr-3 file:rounded-[var(--radius-md)] file:border file:border-border-strong file:bg-transparent file:px-3 file:py-1.5 file:text-ink"
        />
      </div>
      <TextField label="Passphrase" type="password" autoComplete="off" value={passphrase} onChange={(e) => setPassphrase(e.target.value)} required />
      <p className="text-xs text-muted">
        Importing merges: new memories are added, changed ones get a new version, nothing is deleted.
      </p>
      {error && <Alert requestId={error.problem.request_id}>{error.problem.detail}</Alert>}
      {result && (
        <p role="status" className="text-sm text-success">
          Imported: {result.created} new, {result.updated} updated, {result.unchanged} already known
          {result.skipped ? `, ${result.skipped} skipped (sensitive or invalid)` : ""},{" "}
          {count(result.procedures, "procedure", "procedures")}.
        </p>
      )}
      <div>
        <Button type="submit" variant="outline" loading={busy} disabled={!file || !passphrase}>
          <Upload className="size-4" aria-hidden /> Import
        </Button>
      </div>
    </form>
  );
}

function ForgetAll({ onDone }: { onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-ink-2">
        Erase every memory and procedure, with their history. Conversations are kept; delete those from the chat page.
      </p>
      {message && (
        <p role="status" className="text-sm text-success">
          {message}
        </p>
      )}
      <div>
        <Button variant="danger" onClick={() => setOpen(true)}>
          Forget everything…
        </Button>
      </div>
      {open && (
        <ConfirmDialog
          title="Erase all memories?"
          confirmLabel="Erase everything"
          busy={busy}
          confirmDisabled={typed !== FORGET_ALL_PHRASE}
          onCancel={() => {
            setOpen(false);
            setTyped("");
          }}
          onConfirm={async () => {
            setBusy(true);
            try {
              const r = await memory.forgetAll();
              setMessage(`Erased ${count(r.memories, "memory", "memories")} and ${count(r.procedures, "procedure", "procedures")}.`);
              setOpen(false);
              setTyped("");
              onDone();
            } finally {
              setBusy(false);
            }
          }}
        >
          <p>This permanently erases everything JARVIS remembers. It cannot be undone; export first if unsure.</p>
          <label className="mt-3 flex flex-col gap-1.5 text-[13px] text-ink-2">
            Type <span className="font-mono text-ink">{FORGET_ALL_PHRASE}</span> to confirm
            <input
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              className="h-10 rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3 font-mono text-sm text-ink focus-visible:border-accent focus-visible:outline-none"
            />
          </label>
        </ConfirmDialog>
      )}
    </div>
  );
}

export function MemoryControls({ onChange, icon }: { onChange: () => void; icon: ReactNode }) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel className="lg:col-span-2">
        <h2 className="mb-4 flex items-center gap-2 text-base font-semibold text-ink">{icon} Learning</h2>
        <LearningSwitches />
      </Panel>
      <Panel>
        <h2 className="mb-1 text-base font-semibold text-ink">Export</h2>
        <p className="mb-4 text-sm text-ink-2">An encrypted copy of all memories, their history and procedures.</p>
        <ExportForm />
      </Panel>
      <Panel>
        <h2 className="mb-1 text-base font-semibold text-ink">Import</h2>
        <p className="mb-4 text-sm text-ink-2">Bring back memories from an exported file.</p>
        <ImportForm onImported={onChange} />
      </Panel>
      <Panel className="lg:col-span-2">
        <h2 className="mb-1 text-base font-semibold text-ink">Database backups</h2>
        <p className="text-sm text-ink-2">
          Full backups of the JARVIS database (all conversations and memories) run from the computer that hosts
          JARVIS: <code className="font-mono text-[13px] text-ink">scripts\backup.ps1</code>. Each one is checked by
          restoring it into a scratch database. Keeping a copy off this computer is up to you.
        </p>
      </Panel>
      <Panel className="border-danger/30 lg:col-span-2">
        <h2 className="mb-3 text-base font-semibold text-danger">Erase</h2>
        <ForgetAll onDone={onChange} />
      </Panel>
    </div>
  );
}
