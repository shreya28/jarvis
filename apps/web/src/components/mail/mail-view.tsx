"use client";

import { useCallback, useEffect, useState } from "react";
import { BellRing, Inbox, Mail, RefreshCw, Search, Send, Sparkles, Unplug } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, EmptyState, PageHeader, Panel, Segmented, Skeleton } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  CATEGORY_LABEL,
  citationParts,
  connectOutcome,
  dueLabel,
  mail,
  PRIORITY_TONE,
  sendBlocker,
  type Analysis,
  type Draft,
  type MailMessage,
  type MailStatus,
  type SearchHit,
  type Summary,
  type Thread,
} from "@/lib/mail";
import { useAsync } from "@/lib/use-async";

const AREA =
  "w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3.5 py-2.5 text-[15px] text-ink placeholder:text-muted focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";
const INPUT = AREA.replace("py-2.5", "h-10 py-0");

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function useAction() {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const run = useCallback(async <T,>(key: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(key);
    setError(null);
    try {
      return await fn();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err
          : new ApiError({ type: "about:blank", title: "Error", status: 0, detail: "Something went wrong." }),
      );
      return undefined;
    } finally {
      setBusy(null);
    }
  }, []);
  return { busy, error, run, clear: () => setError(null) };
}

// ------------------------------------------------------------------------------------------ setup

function SetupSteps({ note }: { note: string | null }) {
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Set up Gmail</h2>
      <p className="mt-1 text-sm text-ink-2">
        {note ?? "JARVIS needs your own Google OAuth client before it can connect."} You do this once, in your
        own Google account; JARVIS never sees your Google password.
      </p>
      <ol className="mt-4 list-decimal space-y-1.5 pl-5 text-sm text-ink-2">
        <li>In Google Cloud Console, create a project and enable the Gmail API.</li>
        <li>Under OAuth consent screen, choose External, keep it in Testing, and add your Gmail address as a test user.</li>
        <li>
          Create an OAuth client of type Web application with the redirect URI{" "}
          <code className="font-mono text-[13px] text-ink">http://127.0.0.1:3040/api/v1/mail/oauth/callback</code>.
        </li>
        <li>
          Put the client ID and secret in <code className="font-mono text-[13px] text-ink">.env</code> as{" "}
          <code className="font-mono text-[13px] text-ink">JARVIS_GOOGLE_CLIENT_ID</code> and{" "}
          <code className="font-mono text-[13px] text-ink">JARVIS_GOOGLE_CLIENT_SECRET</code>, then restart the API.
        </li>
      </ol>
      <p className="mt-3 text-[13px] text-muted">The full guide is in the README, under Gmail.</p>
    </Panel>
  );
}

function ConnectPanel({ status, onError }: { status: MailStatus; onError: (e: ApiError) => void }) {
  const [busy, setBusy] = useState(false);
  async function connect() {
    setBusy(true);
    try {
      window.location.assign((await mail.connect()).url);
    } catch (err) {
      if (err instanceof ApiError) onError(err);
      setBusy(false);
    }
  }
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">{status.needs_reconnect ? "Reconnect Gmail" : "Connect Gmail"}</h2>
      {status.needs_reconnect && (
        <p className="mt-1 text-sm text-warning">
          Google no longer accepts JARVIS&apos;s access{status.email ? ` to ${status.email}` : ""}. This happens after 7
          days while your Google app is in Testing, or if you removed access. Connect again to continue.
        </p>
      )}
      <ul className="mt-3 space-y-1 text-sm text-ink-2">
        <li>JARVIS asks Google for two permissions: read your mail, and create drafts.</li>
        <li>It keeps sender, subject, snippet and its own triage for the last few weeks; email bodies are not stored.</li>
        <li>Nothing is ever sent unless you press Send, or approve an agent&apos;s request with a code.</li>
        <li>Disconnect at any time: access is revoked at Google and everything JARVIS kept is deleted.</li>
      </ul>
      <Button className="mt-5" onClick={connect} loading={busy}>
        <Mail className="size-4" aria-hidden /> {status.needs_reconnect ? "Reconnect Gmail" : "Connect Gmail"}
      </Button>
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ inbox

function MessageRow({ m, onOpen, active }: { m: MailMessage | SearchHit; onOpen: (t: string) => void; active: boolean }) {
  const full = "reasons" in m ? m : null;
  const due = full ? dueLabel(full.days_left) : null;
  return (
    <li>
      <button
        type="button"
        onClick={() => onOpen(m.thread_id)}
        aria-current={active || undefined}
        className={`w-full border-b border-border px-1 py-3 text-left last:border-b-0 hover:bg-surface-hover ${active ? "bg-surface-hover" : ""}`}
      >
        <div className="flex flex-wrap items-center gap-2">
          <span className={`text-sm ${full?.unread ? "font-semibold text-ink" : "text-ink-2"}`}>{m.from}</span>
          {m.priority && m.priority !== "normal" && (
            <Badge tone={PRIORITY_TONE[m.priority]}>{m.priority === "high" ? "High priority" : "Low"}</Badge>
          )}
          {m.category && <Badge>{CATEGORY_LABEL[m.category] ?? m.category}</Badge>}
          {due && <Badge tone="warning">{due}</Badge>}
          {full?.needs_reply && <Badge tone="accent">Needs reply</Badge>}
          <span className="ml-auto text-xs text-muted tabular-nums">{when(m.received_at)}</span>
        </div>
        <p className="mt-1 truncate text-sm text-ink">{m.subject || "(no subject)"}</p>
        <p className="truncate text-[13px] text-muted">{m.snippet}</p>
        {full && full.reasons.length > 0 && (
          <p className="mt-1 text-xs text-muted">Why: {full.reasons.join(" · ")}</p>
        )}
      </button>
    </li>
  );
}

function SummaryPanel({ onOpen }: { onOpen: (t: string) => void }) {
  const [period, setPeriod] = useState<"today" | "yesterday" | "week">("today");
  const [result, setResult] = useState<Summary | null>(null);
  const act = useAction();
  return (
    <Panel>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-semibold text-ink">Summary</h2>
        <div className="flex items-center gap-2">
          <Segmented
            label="Period"
            value={period}
            onChange={setPeriod}
            options={[
              { value: "today", label: "Today" },
              { value: "yesterday", label: "Yesterday" },
              { value: "week", label: "This week" },
            ]}
          />
          <Button
            variant="outline"
            loading={act.busy === "sum"}
            onClick={async () => setResult((await act.run("sum", () => mail.summary(period))) ?? null)}
          >
            <Sparkles className="size-4" aria-hidden /> Summarise
          </Button>
        </div>
      </div>
      {act.error && (
        <div className="mt-3">
          <Alert requestId={act.error.requestId}>{act.error.message}</Alert>
        </div>
      )}
      {result && (
        <div className="mt-4">
          <p className="text-xs text-muted">
            {result.generated_by === "model"
              ? `Written by ${result.model} from ${result.total} email${result.total === 1 ? "" : "s"}; numbers point to the sources.`
              : "No model answered, so this is JARVIS's own count."}
          </p>
          <div className="mt-2 text-sm whitespace-pre-wrap text-ink">
            {citationParts(result.summary).map((part, i) => {
              if (typeof part === "string") return <span key={i}>{part}</span>;
              const src = result.sources.find((s) => s.n === part);
              return src ? (
                <button
                  key={i}
                  type="button"
                  onClick={() => onOpen(src.thread_id)}
                  className="text-accent hover:underline"
                  title={`${src.from}: ${src.subject}`}
                >
                  [{part}]
                </button>
              ) : null;
            })}
          </div>
        </div>
      )}
    </Panel>
  );
}

// ----------------------------------------------------------------------------------------- thread

function ThreadPanel({ id, onDraft }: { id: string; onDraft: () => void }) {
  const thread = useAsync<Thread>(() => mail.thread(id), [id]);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [instructions, setInstructions] = useState("");
  const [follow, setFollow] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const act = useAction();

  async function draft(input: { instructions?: string; body?: string }) {
    const d = await act.run("draft", () => mail.draft(id, input));
    if (d) {
      setInstructions("");
      setDone("Draft saved below and in your Gmail drafts. It has not been sent.");
      onDraft();
    }
  }

  if (thread.status === "loading") return <Skeleton className="h-64" />;
  if (thread.status === "error")
    return <Alert requestId={thread.error.requestId}>{thread.error.message}</Alert>;
  const th = thread.data;
  return (
    <Panel>
      <h2 className="text-base font-semibold text-ink">{th.subject || "(no subject)"}</h2>
      <p className="text-xs text-muted">Read live from Gmail; email text is written by its senders.</p>
      <ol className="mt-4 space-y-4">
        {th.messages.map((m) => (
          <li key={m.id} className="rounded-[var(--radius-md)] border border-border p-3">
            <div className="flex flex-wrap items-center gap-2 text-[13px]">
              <span className="font-medium text-ink">{m.from_me ? "You" : m.from}</span>
              <span className="text-muted">{m.from_me ? "" : m.from_addr}</span>
              <span className="ml-auto text-xs text-muted">{when(m.date)}</span>
            </div>
            {m.deadlines.length > 0 && (
              <div className="mt-1 flex flex-wrap gap-1">
                {m.deadlines.map((d) => (
                  <Badge key={d.date} tone="warning">
                    Deadline {d.date} · “{d.phrase}”
                  </Badge>
                ))}
              </div>
            )}
            <p className="mt-2 text-sm whitespace-pre-wrap text-ink-2">{m.text}</p>
          </li>
        ))}
      </ol>

      <div className="mt-5 flex flex-wrap gap-2">
        <Button
          variant="outline"
          loading={act.busy === "analyse"}
          onClick={async () => setAnalysis((await act.run("analyse", () => mail.analyse(id))) ?? null)}
        >
          <Sparkles className="size-4" aria-hidden /> Analyse thread
        </Button>
      </div>
      {analysis && (
        <div className="mt-3 rounded-[var(--radius-md)] border border-border p-3 text-sm">
          <p className="text-xs text-muted">
            {analysis.model ? `By ${analysis.model}` : analysis.note} · {analysis.messages} messages ·{" "}
            {analysis.participants.join(", ")}
          </p>
          {analysis.analysis && <p className="mt-2 whitespace-pre-wrap text-ink">{analysis.analysis}</p>}
        </div>
      )}

      <div className="mt-6 border-t border-border pt-4">
        <label htmlFor="reply-instructions" className="text-sm font-medium text-ink">
          Reply
        </label>
        <p className="text-[13px] text-muted">
          Tell JARVIS what to say. It uses only facts from this thread and your words, and writes
          [CONFIRM: …] where it needs something from you. Or write the reply yourself.
        </p>
        <textarea
          id="reply-instructions"
          rows={3}
          className={`${AREA} mt-2`}
          value={instructions}
          onChange={(e) => setInstructions(e.target.value)}
          placeholder="e.g. Thank her and say I will submit the report by the deadline"
        />
        <div className="mt-2 flex flex-wrap gap-2">
          <Button loading={act.busy === "draft"} onClick={() => draft({ instructions })}>
            <Sparkles className="size-4" aria-hidden /> Draft with JARVIS
          </Button>
          <Button
            variant="outline"
            disabled={!instructions.trim() || act.busy !== null}
            onClick={() => draft({ body: instructions })}
          >
            Save as my reply
          </Button>
        </div>
      </div>

      <div className="mt-5 flex flex-wrap items-end gap-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="follow-date" className="text-[13px] font-medium text-ink-2">
            Remind me to follow up on
          </label>
          <input id="follow-date" type="date" className={`${INPUT} w-44`} value={follow} onChange={(e) => setFollow(e.target.value)} />
        </div>
        <Button
          variant="outline"
          disabled={!follow}
          loading={act.busy === "follow"}
          onClick={async () => {
            const r = await act.run("follow", () => mail.setFollowUp(id, new Date(`${follow}T09:00`).toISOString(), ""));
            if (r) {
              setFollow("");
              setDone(`Follow-up set for ${follow}. JARVIS will notify you then, unless they reply first.`);
              onDraft();
            }
          }}
        >
          <BellRing className="size-4" aria-hidden /> Set reminder
        </Button>
      </div>
      {done && <p className="mt-3 text-sm text-success" role="status">{done}</p>}
      {act.error && (
        <div className="mt-3">
          <Alert requestId={act.error.requestId}>{act.error.message}</Alert>
        </div>
      )}
    </Panel>
  );
}

// ----------------------------------------------------------------------------------------- drafts

function DraftCard({ d, onChange }: { d: Draft; onChange: () => void }) {
  const [subject, setSubject] = useState(d.subject);
  const [body, setBody] = useState(d.body);
  const [confirming, setConfirming] = useState(false);
  const act = useAction();
  const dirty = subject !== d.subject || body !== d.body;
  const blocker = dirty ? "Save your changes first." : sendBlocker(d);
  return (
    <li className="rounded-[var(--radius-md)] border border-border p-3">
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <span className="text-ink-2">To {d.to.join(", ")}</span>
        <Badge>{d.created_by === "owner" ? "You" : "Agent"}</Badge>
        {d.has_placeholders && <Badge tone="warning">Has [CONFIRM] placeholders</Badge>}
      </div>
      <label className="mt-2 block text-[13px] font-medium text-ink-2" htmlFor={`s-${d.id}`}>
        Subject
      </label>
      <input id={`s-${d.id}`} className={INPUT} value={subject} onChange={(e) => setSubject(e.target.value)} />
      <label className="mt-2 block text-[13px] font-medium text-ink-2" htmlFor={`b-${d.id}`}>
        Message
      </label>
      <textarea id={`b-${d.id}`} rows={6} className={AREA} value={body} onChange={(e) => setBody(e.target.value)} />
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Button
          variant="outline"
          disabled={!dirty}
          loading={act.busy === "save"}
          onClick={async () => (await act.run("save", () => mail.updateDraft(d.id, subject, body))) && onChange()}
        >
          Save
        </Button>
        <Button disabled={blocker !== null} onClick={() => setConfirming(true)}>
          <Send className="size-4" aria-hidden /> Send…
        </Button>
        <Button
          variant="ghost"
          loading={act.busy === "discard"}
          onClick={async () => {
            await act.run("discard", () => mail.discardDraft(d.id));
            onChange();
          }}
        >
          Discard
        </Button>
        {blocker && <span className="text-xs text-muted">{blocker}</span>}
      </div>
      {act.error && (
        <div className="mt-2">
          <Alert requestId={act.error.requestId}>{act.error.message}</Alert>
        </div>
      )}
      {confirming && (
        <ConfirmDialog
          title="Send this email?"
          confirmLabel="Send email"
          busy={act.busy === "send"}
          onCancel={() => setConfirming(false)}
          onConfirm={async () => {
            const sent = await act.run("send", () => mail.send(d.id));
            setConfirming(false);
            if (sent) onChange();
          }}
        >
          <p>
            To <strong className="text-ink">{d.to.join(", ")}</strong>
          </p>
          <p className="mt-1">
            Subject <strong className="text-ink">{d.subject}</strong>
          </p>
          <p className="mt-2">It goes from your Gmail account and cannot be unsent. Check the message is accurate.</p>
        </ConfirmDialog>
      )}
    </li>
  );
}

// ------------------------------------------------------------------------------------------- view

export function MailView() {
  const status = useAsync(() => mail.status(), []);
  // The outcome of Google's redirect (?gmail=…). Shown only after status loads, so server and client markup match.
  const [banner] = useState(() =>
    typeof window === "undefined" ? null : connectOutcome(new URLSearchParams(window.location.search).get("gmail")),
  );
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    if (window.location.search.includes("gmail=")) window.history.replaceState(null, "", "/mail");
  }, []);

  if (status.status === "loading") return <Skeleton className="h-96" />;
  if (status.status === "error") return <Alert requestId={status.error.requestId}>{status.error.message}</Alert>;
  const st = status.data;

  return (
    <div>
      <PageHeader
        title="Mail"
        description={
          st.connected
            ? `${st.email} · last ${st.sync_days} days · sending always needs your approval`
            : "Read, triage and draft your Gmail. Sending always needs your approval."
        }
      />
      {banner && (
        <div
          role="status"
          className={`mb-4 rounded-[var(--radius-md)] border px-3.5 py-2.5 text-sm ${banner.tone === "success" ? "border-success/40 bg-success/10" : "border-warning/40 bg-warning/10"} text-ink`}
        >
          {banner.text}
        </div>
      )}
      {error && (
        <div className="mb-4">
          <Alert requestId={error.requestId}>{error.message}</Alert>
        </div>
      )}
      {!st.configured ? (
        <SetupSteps note={st.setup_note} />
      ) : !st.connected ? (
        <ConnectPanel status={st} onError={setError} />
      ) : (
        <Connected status={st} onStatus={status.reload} />
      )}
    </div>
  );
}

function Connected({ status, onStatus }: { status: MailStatus; onStatus: () => Promise<unknown> }) {
  const [category, setCategory] = useState("");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [disconnecting, setDisconnecting] = useState(false);
  const inbox = useAsync(() => mail.messages({ category: category || undefined }), [category]);
  const attention = useAsync(() => mail.attention(), []);
  const drafts = useAsync(() => mail.drafts(), []);
  const followUps = useAsync(() => mail.followUps(), []);
  const act = useAction();

  const refresh = useCallback(async () => {
    await Promise.all([inbox.reload(), attention.reload(), drafts.reload(), followUps.reload()]);
  }, [inbox, attention, drafts, followUps]);

  // First visit after connecting: nothing synced yet.
  useEffect(() => {
    if (!status.last_sync_at) void act.run("sync", () => mail.sync()).then(() => Promise.all([refresh(), onStatus()]));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, on mount
  }, []);

  const pending = drafts.data?.items.filter((d) => d.status === "draft") ?? [];
  const att = attention.data;

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div className="flex min-w-0 flex-col gap-6">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            loading={act.busy === "sync"}
            onClick={async () => {
              await act.run("sync", () => mail.sync());
              await Promise.all([refresh(), onStatus()]);
            }}
          >
            <RefreshCw className="size-4" aria-hidden /> Sync now
          </Button>
          <span className="text-xs text-muted">
            {status.last_sync_at ? `Synced ${when(status.last_sync_at)}` : "Not synced yet"}
          </span>
          <Button variant="ghost" className="ml-auto" onClick={() => setDisconnecting(true)}>
            <Unplug className="size-4" aria-hidden /> Disconnect
          </Button>
        </div>
        {act.error && <Alert requestId={act.error.requestId}>{act.error.message}</Alert>}

        <SummaryPanel onOpen={setOpen} />

        <Panel>
          <h2 className="text-base font-semibold text-ink">Needs your attention</h2>
          {!att ? (
            <Skeleton className="mt-3 h-24" />
          ) : att.messages.length + att.waiting_for_reply.length + att.follow_ups_due.length === 0 ? (
            <p className="mt-2 text-sm text-muted">Nothing urgent in the last {status.sync_days} days.</p>
          ) : (
            <>
              <ul className="mt-2">
                {att.messages.map((m) => (
                  <MessageRow key={m.id} m={m} onOpen={setOpen} active={open === m.thread_id} />
                ))}
              </ul>
              {att.follow_ups_due.length > 0 && (
                <p className="mt-3 text-sm text-warning">
                  {att.follow_ups_due.length} follow-up{att.follow_ups_due.length === 1 ? " is" : "s are"} due.
                </p>
              )}
              {att.waiting_for_reply.length > 0 && (
                <div className="mt-3">
                  <h3 className="text-sm font-medium text-ink">Waiting for a reply</h3>
                  <ul className="mt-1 space-y-1 text-sm">
                    {att.waiting_for_reply.map((w) => (
                      <li key={w.thread_id}>
                        <button type="button" className="text-left text-ink-2 hover:text-ink" onClick={() => setOpen(w.thread_id)}>
                          {w.subject || "(no subject)"} <span className="text-muted">· to {w.to.join(", ")} · {w.days} days ago</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}
        </Panel>

        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-semibold text-ink">Inbox</h2>
            <label className="sr-only" htmlFor="mail-category">
              Category
            </label>
            <select
              id="mail-category"
              className={`${INPUT} w-auto`}
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="">All categories</option>
              {Object.entries(CATEGORY_LABEL).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
          </div>
          <form
            className="mt-3 flex gap-2"
            onSubmit={async (e) => {
              e.preventDefault();
              if (!query.trim()) return setHits(null);
              setHits((await act.run("search", () => mail.search(query.trim())))?.items ?? null);
            }}
          >
            <label className="sr-only" htmlFor="mail-search">
              Search Gmail
            </label>
            <input
              id="mail-search"
              className={INPUT}
              placeholder="Search Gmail, e.g. internship or from:coordinator"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <Button variant="outline" type="submit" loading={act.busy === "search"}>
              <Search className="size-4" aria-hidden /> Search
            </Button>
          </form>
          {hits ? (
            <>
              <p className="mt-3 text-xs text-muted">
                {hits.length} result{hits.length === 1 ? "" : "s"} from Gmail.{" "}
                <button type="button" className="text-accent hover:underline" onClick={() => setHits(null)}>
                  Back to inbox
                </button>
              </p>
              <ul className="mt-1">
                {hits.map((m) => (
                  <MessageRow key={m.id} m={m} onOpen={setOpen} active={open === m.thread_id} />
                ))}
              </ul>
            </>
          ) : inbox.status === "ready" && inbox.data.items.length === 0 ? (
            <EmptyState icon={<Inbox className="size-6" />} title="No emails here">
              Nothing in this view from the last {status.sync_days} days.
            </EmptyState>
          ) : (
            <ul className="mt-2">
              {inbox.data?.items.map((m) => (
                <MessageRow key={m.id} m={m} onOpen={setOpen} active={open === m.thread_id} />
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <div className="flex min-w-0 flex-col gap-6">
        {open ? (
          <ThreadPanel key={open} id={open} onDraft={refresh} />
        ) : (
          <EmptyState icon={<Mail className="size-6" />} title="Open an email">
            Choose an email to read the thread, analyse it, draft a reply or set a reminder.
          </EmptyState>
        )}

        <Panel>
          <h2 className="text-base font-semibold text-ink">Drafts</h2>
          <p className="text-[13px] text-muted">Saved in your Gmail drafts too. Nothing here has been sent.</p>
          {pending.length === 0 ? (
            <p className="mt-2 text-sm text-muted">No drafts.</p>
          ) : (
            <ul className="mt-3 space-y-3">
              {pending.map((d) => (
                <DraftCard key={`${d.id}-${d.subject}-${d.body.length}`} d={d} onChange={refresh} />
              ))}
            </ul>
          )}
        </Panel>

        <Panel>
          <h2 className="text-base font-semibold text-ink">Follow-ups</h2>
          {(followUps.data?.items.length ?? 0) === 0 ? (
            <p className="mt-2 text-sm text-muted">No reminders set.</p>
          ) : (
            <ul className="mt-2 space-y-2">
              {followUps.data?.items.map((f) => (
                <li key={f.id} className="flex flex-wrap items-center gap-2 text-sm">
                  <button type="button" className="text-left text-ink hover:underline" onClick={() => setOpen(f.thread_id)}>
                    {f.subject}
                  </button>
                  <Badge tone={f.overdue ? "warning" : "neutral"}>{f.overdue ? "Due now" : when(f.due_at)}</Badge>
                  <Button
                    variant="ghost"
                    className="ml-auto h-8"
                    onClick={async () => {
                      await act.run("done", () => mail.doneFollowUp(f.id));
                      await refresh();
                    }}
                  >
                    Done
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      {disconnecting && (
        <ConfirmDialog
          title="Disconnect Gmail?"
          confirmLabel="Disconnect"
          busy={act.busy === "disconnect"}
          onCancel={() => setDisconnecting(false)}
          onConfirm={async () => {
            await act.run("disconnect", () => mail.disconnect());
            setDisconnecting(false);
            await onStatus();
          }}
        >
          JARVIS revokes its access at Google and deletes everything it kept: triage, drafts saved here and
          reminders. Your Gmail itself is not changed; drafts already in Gmail stay there.
        </ConfirmDialog>
      )}
    </div>
  );
}
