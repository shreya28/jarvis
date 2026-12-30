"use client";

import Link from "next/link";
import { useCallback, useState } from "react";
import { History, Play, Plus, Radar, Trash2 } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, EmptyState, PageHeader, Panel, Skeleton, Switch, TextField } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  deliveryText,
  everyText,
  frequencyOptions,
  proactive,
  scheduleText,
  SOURCE_ORDER,
  SOURCE_TEXT,
  STATUS_TEXT,
  STATUS_TONE,
  websiteProblem,
  whenText,
  type Delivery,
  type KindInfo,
  type Monitor,
  type MonitorPatch,
  type Overview,
  type Prefs,
  type Run,
  type Source,
} from "@/lib/proactive";
import { useAsync } from "@/lib/use-async";

const INPUT =
  "w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3.5 text-[15px] text-ink focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";
const SELECT = `${INPUT} h-10`;

function useAction() {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const run = useCallback(async <T,>(key: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(key);
    setError(null);
    try {
      return await fn();
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError({ type: "about:blank", title: "Error", status: 0, detail: "Something went wrong." }));
      return undefined;
    } finally {
      setBusy(null);
    }
  }, []);
  return { busy, error, run };
}

function ErrorLine({ error }: { error: ApiError | null }) {
  return error ? (
    <div className="mt-3">
      <Alert requestId={error.requestId}>{error.message}</Alert>
    </div>
  ) : null;
}

// --------------------------------------------------------------------------------------- controls

function ControlsPanel({ prefs, overview, onChange }: { prefs: Prefs; overview: Overview; onChange: (p: Prefs) => void }) {
  const act = useAction();
  const save = (body: Parameters<typeof proactive.savePrefs>[0]) =>
    void act.run("prefs", async () => onChange(await proactive.savePrefs(body)));
  const q = overview.quiet_hours;
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Background controls</h2>
      <div className="mt-4 space-y-4">
        <Switch
          checked={prefs.background}
          onChange={(v) => save({ background: v })}
          label="Run monitors in the background"
          description="Off pauses every monitor. Runs missed while paused are not made up later."
        />
        <Switch
          checked={prefs.agents_may_propose}
          onChange={(v) => save({ agents_may_propose: v })}
          label="Let agents propose monitors"
          description="Each proposal needs your approval and arrives switched off. Agents can never turn a monitor on."
        />
        <div className="rounded-[var(--radius-md)] border border-border px-3.5 py-3 text-sm">
          <p className="font-medium text-ink">Quiet hours</p>
          <p className="mt-0.5 text-[13px] text-muted">
            {q.enabled ? `${q.start} to ${q.end} (${overview.timezone}). Notifications found then wait until quiet hours end.` : "Off. Notifications arrive as soon as something is found."}
            {overview.in_quiet_hours && overview.quiet_until ? ` Quiet now, until ${whenText(overview.quiet_until)}.` : ""}{" "}
            <Link href="/settings" className="text-accent underline underline-offset-2">
              Change in Settings
            </Link>
          </p>
        </div>
      </div>
      <ErrorLine error={act.error} />
    </Panel>
  );
}

function AccessPanel({ prefs, onChange, monitors }: { prefs: Prefs; onChange: (p: Prefs) => void; monitors: Monitor[] }) {
  const act = useAction();
  const using = (s: Source) => monitors.filter((m) => m.enabled && m.sources.includes(s)).length;
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Data access</h2>
      <p className="mt-1 text-[13px] text-muted">
        What monitors may read. All off to begin with. Your own tasks, reminders and agent runs need no permission. Turning a source off makes monitors that need it skip their runs and say why.
      </p>
      <div className="mt-4 space-y-4">
        {SOURCE_ORDER.map((s) => (
          <Switch
            key={s}
            checked={prefs.sources[s]}
            onChange={(v) => void act.run(s, async () => onChange(await proactive.savePrefs({ sources: { [s]: v } })))}
            label={SOURCE_TEXT[s].label}
            description={`${SOURCE_TEXT[s].detail}${prefs.sources[s] && using(s) ? ` · used by ${using(s)} monitor(s)` : ""}`}
          />
        ))}
      </div>
      <ErrorLine error={act.error} />
    </Panel>
  );
}

// ---------------------------------------------------------------------------------------- monitors

function ConfigFields({ kind, config, set }: { kind: KindInfo["kind"]; config: Record<string, unknown>; set: (c: Record<string, unknown>) => void }) {
  const v = (k: string) => config[k];
  const num = (k: string, label: string, min: number, max: number, hint?: string) => (
    <TextField
      label={label}
      type="number"
      min={min}
      max={max}
      hint={hint}
      value={String(v(k) ?? "")}
      onChange={(e) => set({ ...config, [k]: e.target.value === "" ? "" : Number(e.target.value) })}
    />
  );
  const flag = (k: string, label: string, description?: string) => (
    <Switch checked={Boolean(v(k))} onChange={(b) => set({ ...config, [k]: b })} label={label} description={description} />
  );
  const time = <TextField label="Time of day" type="time" value={String(v("time") ?? "08:00")} onChange={(e) => set({ ...config, time: e.target.value })} />;
  switch (kind) {
    case "briefing":
      return time;
    case "deadlines":
      return (
        <div className="grid gap-3 sm:grid-cols-2">
          {time}
          {num("days", "Look ahead (days)", 1, 30)}
        </div>
      );
    case "followups":
      return (
        <div className="grid gap-3 sm:grid-cols-2">
          {time}
          {num("stale_days", "Nudge after (days unchanged)", 1, 30)}
        </div>
      );
    case "projects":
      return num("stale_hours", "Remind about waiting approvals after (hours)", 1, 72);
    case "internships":
      return (
        <div className="space-y-3">
          {num("min_match", "Minimum match score", 0, 100)}
          {flag("refresh_boards", "Refresh company boards first", "Reads the public boards of companies you follow on the Career page.")}
        </div>
      );
    case "email":
      return flag("only_high_priority", "Only high-priority mail", "Off: also mail that may need a reply.");
    case "github":
      return (
        <div className="space-y-3">
          <TextField
            label="Repositories (optional)"
            hint="owner/name, separated by commas, up to 10. Empty: repositories imported into the workspace."
            value={Array.isArray(v("repos")) ? (v("repos") as string[]).join(", ") : String(v("repos") ?? "")}
            onChange={(e) => set({ ...config, repos: e.target.value.split(",").map((r) => r.trim()).filter(Boolean) })}
          />
          {flag("failed_runs", "Failed workflow runs")}
          {flag("new_pull_requests", "New pull requests")}
          {flag("security_alerts", "Security alerts")}
        </div>
      );
    case "website":
      return (
        <div className="space-y-3">
          <TextField label="Page address" type="url" placeholder="https://" value={String(v("url") ?? "")} onChange={(e) => set({ ...config, url: e.target.value })} />
          <TextField
            label="Watch for a phrase (optional)"
            hint="Empty: tell me when the page's text changes."
            value={String(v("contains") ?? "")}
            onChange={(e) => set({ ...config, contains: e.target.value })}
          />
        </div>
      );
    default:
      return null;
  }
}

function FrequencyField({ k, value, onChange }: { k: KindInfo; value: number; onChange: (n: number) => void }) {
  if (k.daily) return null;
  return (
    <label className="block text-[13px] font-medium text-ink-2">
      How often
      <select className={`${SELECT} mt-1.5`} value={value} onChange={(e) => onChange(Number(e.target.value))}>
        {frequencyOptions(k, value).map((m) => (
          <option key={m} value={m}>
            {everyText(m)}
          </option>
        ))}
      </select>
    </label>
  );
}

function DeliveryField({ value, onChange }: { value: Delivery; onChange: (d: Delivery) => void }) {
  return (
    <label className="block text-[13px] font-medium text-ink-2">
      When something is found
      <select className={`${SELECT} mt-1.5`} value={value} onChange={(e) => onChange(e.target.value as Delivery)}>
        <option value="notify">Notify me</option>
        <option value="feed">Only show it on this page</option>
      </select>
    </label>
  );
}

function RunHistory({ monitorId }: { monitorId: string }) {
  const runs = useAsync(() => proactive.runs(monitorId), [monitorId]);
  if (runs.status === "loading") return <Skeleton className="mt-3 h-16" />;
  if (runs.status === "error") return <Alert requestId={runs.error.requestId}>{runs.error.message}</Alert>;
  if (!runs.data.length) return <p className="mt-3 text-[13px] text-muted">No runs yet.</p>;
  return (
    <ol className="mt-3 divide-y divide-border text-[13px]" aria-label="Recent runs">
      {runs.data.map((r: Run) => (
        <li key={r.id} className="py-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={STATUS_TONE[r.status]}>{STATUS_TEXT[r.status]}</Badge>
            <span className="text-muted">
              {whenText(r.started_at)} · {r.trigger === "manual" ? "run by you" : "scheduled"}
              {r.found ? ` · ${r.found} new` : ""}
              {r.held ? ` · ${r.held} held for quiet hours` : ""}
            </span>
          </div>
          {r.message && <p className="mt-1 text-ink-2">{r.message}</p>}
        </li>
      ))}
    </ol>
  );
}

function MonitorCard({ m, k, prefs, onChange }: { m: Monitor; k: KindInfo; prefs: Prefs; onChange: () => void }) {
  const act = useAction();
  const [editing, setEditing] = useState(false);
  const [history, setHistory] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [draft, setDraft] = useState<Record<string, unknown>>(m.config);
  const [last, setLast] = useState<Run | null>(null);
  const patch = (body: MonitorPatch) => void act.run("patch", async () => { await proactive.update(m.id, body); onChange(); });
  const blocked = m.missing_access.length > 0;
  const problem = m.kind === "website" ? websiteProblem(String(draft.url ?? "")) : null;
  return (
    <li className="py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-medium text-ink">{m.name}</p>
          <p className="mt-0.5 text-[13px] text-muted">
            {m.kind_title} · {scheduleText(m)} · {deliveryText(m)}
            {m.created_by !== "owner" ? ` · proposed by the ${m.created_by} agent` : ""}
          </p>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[12px]">
            {m.last_status && <Badge tone={STATUS_TONE[m.last_status]}>{STATUS_TEXT[m.last_status]}</Badge>}
            {m.failures > 1 && <Badge tone="danger">{m.failures} failures in a row</Badge>}
            {m.enabled && m.next_run_at && <span className="text-muted">next {whenText(m.next_run_at)}</span>}
            {m.running && <span className="text-muted">running now…</span>}
          </div>
          {m.last_message && <p className="mt-1 text-[13px] text-ink-2">{m.last_message}</p>}
          {blocked && (
            <p className="mt-1 text-[13px] text-warning">
              Needs data access to {m.missing_access.map((s) => SOURCE_TEXT[s].label).join(", ")}.
            </p>
          )}
          {m.needs && <p className="mt-1 text-[12px] text-muted">{m.needs}</p>}
        </div>
        <Switch
          checked={m.enabled}
          disabled={act.busy !== null || (!m.enabled && blocked)}
          onChange={(v) => patch({ enabled: v })}
          label={m.enabled ? "On" : "Off"}
        />
      </div>
      <div className="mt-2 flex flex-wrap gap-2">
        <Button
          variant="outline"
          loading={act.busy === "run"}
          onClick={() => void act.run("run", async () => { setLast(await proactive.runNow(m.id)); onChange(); })}
        >
          <Play className="size-4" aria-hidden /> Run now
        </Button>
        <Button variant="ghost" onClick={() => { setDraft(m.config); setEditing(!editing); }} aria-expanded={editing}>
          Change
        </Button>
        <Button variant="ghost" onClick={() => setHistory(!history)} aria-expanded={history}>
          <History className="size-4" aria-hidden /> History
        </Button>
        <Button variant="ghost" aria-label={`Delete ${m.name}`} onClick={() => setRemoving(true)}>
          <Trash2 className="size-4" aria-hidden />
        </Button>
      </div>
      {last && (
        <p role="status" className="mt-2 text-[13px] text-ink-2">
          {STATUS_TEXT[last.status]}: {last.message}
          {last.found ? ` ${last.found} new.` : ""}
        </p>
      )}
      {editing && (
        <form
          className="mt-3 space-y-3 rounded-[var(--radius-md)] border border-border p-3.5"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run("save", async () => { await proactive.update(m.id, { config: draft }); setEditing(false); onChange(); });
          }}
        >
          <ConfigFields kind={m.kind} config={draft} set={setDraft} />
          <div className="grid gap-3 sm:grid-cols-2">
            <FrequencyField k={k} value={m.every_minutes} onChange={(n) => patch({ every_minutes: n })} />
            <DeliveryField value={m.delivery} onChange={(d) => patch({ delivery: d })} />
          </div>
          {problem && <p className="text-[13px] text-danger">{problem}</p>}
          <Button type="submit" variant="outline" disabled={!!problem} loading={act.busy === "save"}>
            Save settings
          </Button>
        </form>
      )}
      {history && <RunHistory key={m.last_run_at ?? "none"} monitorId={m.id} />}
      <ErrorLine error={act.error} />
      {removing && (
        <ConfirmDialog
          title={`Delete “${m.name}”?`}
          confirmLabel="Delete monitor"
          busy={act.busy === "rm"}
          onCancel={() => setRemoving(false)}
          onConfirm={() => void act.run("rm", async () => { await proactive.remove(m.id); setRemoving(false); onChange(); })}
        >
          <p>Its settings and run history are deleted. Notifications it already sent stay.</p>
        </ConfirmDialog>
      )}
      {!prefs.background && m.enabled && <p className="mt-2 text-[12px] text-muted">Paused: background execution is off.</p>}
    </li>
  );
}

function AddMonitor({ kinds, monitors, onAdded }: { kinds: KindInfo[]; monitors: Monitor[]; onAdded: () => void }) {
  const act = useAction();
  const taken = new Set(monitors.map((m) => m.kind));
  const free = kinds.filter((k) => !k.single || !taken.has(k.kind));
  const [kind, setKind] = useState<KindInfo["kind"] | "">("");
  const k = kinds.find((x) => x.kind === kind);
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [every, setEvery] = useState(60);
  const [delivery, setDelivery] = useState<Delivery>("notify");
  const pick = (value: string) => {
    const next = kinds.find((x) => x.kind === value);
    setKind(next ? next.kind : "");
    setConfig(next ? { ...next.defaults } : {});
    setEvery(next ? next.default_minutes : 60);
  };
  const problem = kind === "website" ? websiteProblem(String(config.url ?? "")) : null;
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Add a monitor</h2>
      <p className="mt-1 text-[13px] text-muted">New monitors start switched off; turn them on when you are happy with the settings.</p>
      <form
        className="mt-4 space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (!k) return;
          void act.run("add", async () => {
            await proactive.create({ kind: k.kind, config, delivery, every_minutes: k.daily ? undefined : every });
            pick("");
            onAdded();
          });
        }}
      >
        <label className="block text-[13px] font-medium text-ink-2">
          What to watch
          <select className={`${SELECT} mt-1.5`} value={kind} onChange={(e) => pick(e.target.value)}>
            <option value="">Choose…</option>
            {free.map((x) => (
              <option key={x.kind} value={x.kind}>
                {x.title}
              </option>
            ))}
          </select>
        </label>
        {k && (
          <>
            <p className="text-[13px] text-ink-2">{k.description}</p>
            {k.sources.length > 0 && (
              <p className="text-[12px] text-muted">Reads: {k.sources.map((s) => SOURCE_TEXT[s].label).join(", ")}</p>
            )}
            {k.needs && <p className="text-[12px] text-muted">{k.needs}</p>}
            <ConfigFields kind={k.kind} config={config} set={setConfig} />
            <div className="grid gap-3 sm:grid-cols-2">
              <FrequencyField k={k} value={every} onChange={setEvery} />
              <DeliveryField value={delivery} onChange={setDelivery} />
            </div>
            {problem && config.url ? <p className="text-[13px] text-danger">{problem}</p> : null}
            <Button type="submit" disabled={!!problem} loading={act.busy === "add"}>
              <Plus className="size-4" aria-hidden /> Add monitor
            </Button>
          </>
        )}
      </form>
      <ErrorLine error={act.error} />
    </Panel>
  );
}

function FeedPanel({ reloadKey }: { reloadKey: number }) {
  const feed = useAsync(() => proactive.feed(), [reloadKey]);
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Recently found</h2>
      {feed.status === "loading" ? (
        <Skeleton className="mt-3 h-20" />
      ) : feed.status === "error" ? (
        <Alert requestId={feed.error.requestId}>{feed.error.message}</Alert>
      ) : feed.data.length === 0 ? (
        <p className="mt-2 text-[13px] text-muted">Nothing yet. What monitors find appears here, including results they keep to this page.</p>
      ) : (
        <ul className="mt-2 divide-y divide-border">
          {feed.data.slice(0, 20).map((f, i) => (
            <li key={`${f.at}-${i}`} className="py-2.5 text-sm">
              <p className="text-ink">{f.link ? <Link href={f.link} className="underline underline-offset-2">{f.title}</Link> : f.title}</p>
              {f.body && <p className="mt-0.5 whitespace-pre-wrap text-[13px] text-ink-2">{f.body}</p>}
              <p className="mt-0.5 text-[12px] text-muted">
                {f.monitor} · {whenText(f.at)}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

// -------------------------------------------------------------------------------------------- page

export function ProactiveView() {
  const [version, setVersion] = useState(0);
  const data = useAsync(() => Promise.all([proactive.overview(), proactive.kinds(), proactive.prefs(), proactive.monitors()]), []);
  // Reload in place: the page stays on screen and each card keeps its own state.
  const bump = () => {
    void data.reload();
    setVersion((v) => v + 1);
  };
  const [prefsOverride, setPrefs] = useState<Prefs | null>(null);
  if (data.status === "loading") return <Skeleton className="h-96" />;
  if (data.status === "error") return <Alert requestId={data.error.requestId}>{data.error.message}</Alert>;
  if (!data.data) return null;
  const [overview, kinds, loadedPrefs, monitors] = data.data;
  const prefs = prefsOverride ?? loadedPrefs;
  const byKind = Object.fromEntries(kinds.map((k) => [k.kind, k])) as Record<KindInfo["kind"], KindInfo>;
  const onPrefs = (p: Prefs) => {
    setPrefs(p);
    bump();
  };
  return (
    <div>
      <PageHeader
        title="Proactive"
        description={`${overview.enabled} of ${overview.monitors} monitor(s) on${overview.failing ? `, ${overview.failing} failing` : ""} · background ${prefs.background ? "running" : "paused"}${overview.in_quiet_hours ? " · quiet hours now" : ""}`}
      />
      <div className="grid gap-6 xl:grid-cols-[1.4fr_1fr]">
        <div className="space-y-6">
          <Panel>
            <h2 className="text-lg font-semibold text-ink">Monitors</h2>
            <p className="mt-1 text-[13px] text-muted">Monitors only read and tell you. They never send, buy, apply or change anything.</p>
            {monitors.length === 0 ? (
              <div className="mt-4">
                <EmptyState icon={<Radar className="size-6" />} title="No monitors yet">
                  Add a morning briefing, deadline reminders or a website to watch. Nothing runs until you switch it on.
                </EmptyState>
              </div>
            ) : (
              <ul className="mt-2 divide-y divide-border">
                {monitors.map((m) => (
                  <MonitorCard key={m.id} m={m} k={byKind[m.kind]} prefs={prefs} onChange={bump} />
                ))}
              </ul>
            )}
          </Panel>
          <AddMonitor key={`add-${monitors.length}`} kinds={kinds} monitors={monitors} onAdded={bump} />
          <FeedPanel reloadKey={version} />
        </div>
        <div className="space-y-6">
          <ControlsPanel prefs={prefs} overview={overview} onChange={onPrefs} />
          <AccessPanel prefs={prefs} onChange={onPrefs} monitors={monitors} />
        </div>
      </div>
    </div>
  );
}
