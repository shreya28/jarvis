"use client";

import { useCallback, useEffect, useState } from "react";
import { AlarmClock, CalendarCheck, CalendarDays, CheckCircle2, Circle, ListTodo, Mail, Plus, Trash2, Unplug } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, EmptyState, PageHeader, Panel, Segmented, Skeleton, Switch, TextField } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  automationText,
  calendarOutcome,
  DAY_NAMES,
  daysUntil,
  dueText,
  ERASE_PHRASE,
  eventProblem,
  localInputToIso,
  PRIORITY_TONE,
  productivity,
  SOURCE_LABEL,
  type CalendarStatus,
  type Prefs,
  type Proposal,
  type Repeat,
  type Task,
  type TaskPriority,
} from "@/lib/productivity";
import { useAsync } from "@/lib/use-async";

const AREA =
  "w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3.5 py-2.5 text-[15px] text-ink placeholder:text-muted focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";
const SELECT = AREA.replace("py-2.5", "h-10 py-0");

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
        err instanceof ApiError ? err : new ApiError({ type: "about:blank", title: "Error", status: 0, detail: "Something went wrong." }),
      );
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

function when(iso: string | null, allDay = false): string {
  if (!iso) return "";
  if (allDay) return new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
  return new Date(iso).toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

// ------------------------------------------------------------------------------------------ briefing

function BriefingPanel() {
  const [mode, setMode] = useState<"today" | "week">("today");
  const day = useAsync(() => productivity.briefing(), []);
  const week = useAsync(() => (mode === "week" ? productivity.weekly() : Promise.resolve(null)), [mode]);
  const data = mode === "today" ? day : week;
  return (
    <Panel>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-ink">{mode === "today" ? "Today's briefing" : "Weekly summary"}</h2>
        <Segmented
          label="Briefing period"
          value={mode}
          onChange={setMode}
          options={[
            { value: "today", label: "Today" },
            { value: "week", label: "This week" },
          ]}
        />
      </div>
      {data.status === "loading" ? (
        <Skeleton className="mt-4 h-40" />
      ) : data.status === "error" ? (
        <Alert requestId={data.error.requestId}>{data.error.message}</Alert>
      ) : data.data ? (
        <>
          <div className="mt-3 whitespace-pre-wrap text-sm leading-relaxed text-ink">{data.data.markdown.replace(/\*\*/g, "")}</div>
          <p className="mt-3 text-[12px] text-muted">Counted from your tasks, reminders, mail, career and calendar. Nothing here was written by a model.</p>
        </>
      ) : null}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ tasks

function TaskRow({ t, onChange }: { t: Task; onChange: () => void }) {
  const act = useAction();
  const done = t.status === "done";
  const due = dueText(daysUntil(t.due_on));
  return (
    <li className="flex items-start gap-3 py-2.5">
      <button
        type="button"
        role="checkbox"
        aria-checked={done}
        aria-label={done ? `Mark “${t.title}” as not done` : `Mark “${t.title}” as done`}
        className="mt-0.5 text-muted hover:text-accent"
        onClick={() => void act.run("toggle", async () => { await productivity.updateTask(t.id, { status: done ? "open" : "done" }); onChange(); })}
      >
        {done ? <CheckCircle2 className="size-5 text-success" aria-hidden /> : <Circle className="size-5" aria-hidden />}
      </button>
      <div className="min-w-0 flex-1">
        <p className={`text-sm ${done ? "text-muted line-through" : "text-ink"}`}>{t.title}</p>
        <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[12px] text-muted">
          {t.priority !== "normal" && <Badge tone={PRIORITY_TONE[t.priority]}>{t.priority === "high" ? "High" : "Low"}</Badge>}
          {due && !done && <Badge tone={t.overdue ? "danger" : "warning"}>{due}</Badge>}
          {t.project && <Badge>{t.project}</Badge>}
          {t.source !== "owner" && <span>{SOURCE_LABEL[t.source] ?? t.source}</span>}
          {t.estimate_minutes && <span>· {t.estimate_minutes} min</span>}
          {t.scheduled_start && <span>· planned {when(t.scheduled_start)}</span>}
          {t.calendar_event_id && <span>· on your calendar</span>}
        </div>
        <ErrorLine error={act.error} />
      </div>
      <Button variant="ghost" aria-label={`Delete “${t.title}”`} loading={act.busy === "rm"} onClick={() => void act.run("rm", async () => { await productivity.deleteTask(t.id); onChange(); })}>
        <Trash2 className="size-4" aria-hidden />
      </Button>
    </li>
  );
}

function TasksPanel({ onChange, reloadKey }: { onChange: () => void; reloadKey: number }) {
  // `reloadKey` changes when another panel (e.g. applying a schedule) changes tasks.
  const tasks = useAsync(() => productivity.tasks(), [reloadKey]);
  const suggestions = useAsync(() => productivity.emailSuggestions(), []);
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const [priority, setPriority] = useState<TaskPriority>("normal");
  const [estimate, setEstimate] = useState("");
  const [showDone, setShowDone] = useState(false);
  const act = useAction();
  const refresh = () => {
    void tasks.reload();
    void suggestions.reload();
    onChange();
  };
  const list = tasks.status === "ready" ? tasks.data.filter((t) => showDone || t.status !== "done") : [];
  return (
    <Panel>
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-ink">Tasks</h2>
        <Button variant="ghost" onClick={() => setShowDone((v) => !v)}>
          {showDone ? "Hide done" : "Show done"}
        </Button>
      </div>
      <form
        className="mt-3 flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run("add", async () => {
            await productivity.createTask({ title, due_on: due || null, priority, estimate_minutes: estimate ? Number(estimate) : null });
            setTitle("");
            setDue("");
            setEstimate("");
            setPriority("normal");
            refresh();
          });
        }}
      >
        <div className="min-w-56 flex-1">
          <TextField label="New task" value={title} onChange={(e) => setTitle(e.target.value)} required />
        </div>
        <div className="w-40">
          <TextField label="Due" type="date" value={due} onChange={(e) => setDue(e.target.value)} />
        </div>
        <label className="w-32 text-[13px] font-medium text-ink-2">
          Priority
          <select className={`${SELECT} mt-1.5`} value={priority} onChange={(e) => setPriority(e.target.value as TaskPriority)}>
            <option value="high">High</option>
            <option value="normal">Normal</option>
            <option value="low">Low</option>
          </select>
        </label>
        <div className="w-24">
          <TextField label="Minutes" type="number" min={5} max={960} value={estimate} onChange={(e) => setEstimate(e.target.value)} />
        </div>
        <Button type="submit" loading={act.busy === "add"}>
          <Plus className="size-4" aria-hidden /> Add
        </Button>
      </form>
      <ErrorLine error={act.error} />
      {tasks.status === "loading" ? (
        <Skeleton className="mt-4 h-32" />
      ) : tasks.status === "error" ? (
        <Alert requestId={tasks.error.requestId}>{tasks.error.message}</Alert>
      ) : list.length === 0 ? (
        <p className="mt-4 text-sm text-ink-2">No open tasks.</p>
      ) : (
        <ul className="mt-2 divide-y divide-border">
          {list.map((t) => (
            <TaskRow key={t.id} t={t} onChange={refresh} />
          ))}
        </ul>
      )}
      {suggestions.status === "ready" && suggestions.data.length > 0 && (
        <div className="mt-5 border-t border-border pt-4">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Mail className="size-4" aria-hidden /> From your email
          </h3>
          <p className="text-[12px] text-muted">Messages with a deadline or that may need a reply. Nothing is added until you press Add.</p>
          <ul className="mt-2 space-y-1.5">
            {suggestions.data.slice(0, 8).map((s) => (
              <li key={s.gmail_id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <span className="min-w-0 flex-1 text-ink">
                  {s.suggested_title} <span className="text-[12px] text-muted">· {s.from} · {s.reasons.join(", ")}</span>
                </span>
                <Button variant="outline" loading={act.busy === s.gmail_id} onClick={() => void act.run(s.gmail_id, async () => { await productivity.taskFromEmail(s.gmail_id); refresh(); })}>
                  Add
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ reminders

function RemindersPanel() {
  const list = useAsync(() => productivity.reminders(), []);
  const [title, setTitle] = useState("");
  const [at, setAt] = useState("");
  const [repeat, setRepeat] = useState<Repeat>("none");
  const act = useAction();
  return (
    <Panel>
      <h2 className="flex items-center gap-2 text-lg font-semibold text-ink">
        <AlarmClock className="size-5" aria-hidden /> Reminders
      </h2>
      <p className="mt-0.5 text-[13px] text-muted">Reminders arrive as JARVIS notifications while JARVIS is running.</p>
      <form
        className="mt-3 grid gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run("add", async () => {
            await productivity.createReminder({ title, remind_at: localInputToIso(at), repeat });
            setTitle("");
            setAt("");
            setRepeat("none");
            void list.reload();
          });
        }}
      >
        <TextField label="Remind me to" value={title} onChange={(e) => setTitle(e.target.value)} required />
        <div className="grid grid-cols-2 gap-3">
          <TextField label="When" type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} required />
          <label className="text-[13px] font-medium text-ink-2">
            Repeat
            <select className={`${SELECT} mt-1.5`} value={repeat} onChange={(e) => setRepeat(e.target.value as Repeat)}>
              <option value="none">Once</option>
              <option value="daily">Every day</option>
              <option value="weekdays">Weekdays</option>
              <option value="weekly">Every week</option>
            </select>
          </label>
        </div>
        <div>
          <Button type="submit" variant="outline" loading={act.busy === "add"}>
            <Plus className="size-4" aria-hidden /> Add reminder
          </Button>
        </div>
      </form>
      <ErrorLine error={act.error} />
      {list.status === "ready" && list.data.length > 0 && (
        <ul className="mt-3 divide-y divide-border">
          {list.data.map((r) => (
            <li key={r.id} className="flex items-center justify-between gap-3 py-2 text-sm">
              <span className="min-w-0 flex-1 text-ink">
                {r.title}
                <span className="block text-[12px] text-muted">
                  {when(r.remind_at)}
                  {r.repeat !== "none" && ` · repeats ${r.repeat}`}
                  {r.created_by !== "owner" && " · set by an agent"}
                </span>
              </span>
              <Button variant="ghost" aria-label={`Delete reminder “${r.title}”`} onClick={() => void act.run(r.id, async () => { await productivity.deleteReminder(r.id); void list.reload(); })}>
                <Trash2 className="size-4" aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ deadlines

function DeadlinesPanel() {
  const dl = useAsync(() => productivity.deadlines(14), []);
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Deadlines (next 14 days)</h2>
      {dl.status === "loading" ? (
        <Skeleton className="mt-3 h-24" />
      ) : dl.status === "error" ? (
        <Alert requestId={dl.error.requestId}>{dl.error.message}</Alert>
      ) : dl.data.items.length === 0 ? (
        <p className="mt-2 text-sm text-ink-2">Nothing due in the next 14 days.</p>
      ) : (
        <ul className="mt-2 divide-y divide-border">
          {dl.data.items.map((i) => (
            <li key={`${i.kind}-${i.id}-${i.due_on}`} className="flex flex-wrap items-center gap-2 py-2 text-sm">
              <Badge tone={i.overdue ? "danger" : i.days_left <= 2 ? "warning" : "neutral"}>{dueText(i.days_left)}</Badge>
              <a href={i.link} className="min-w-0 flex-1 text-ink hover:underline">
                {i.title}
              </a>
              <span className="text-[12px] text-muted">{i.source}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ schedule

function SchedulePanel({ calendar, onApplied }: { calendar: CalendarStatus; onApplied: () => void }) {
  const [plan, setPlan] = useState<Proposal | null>(null);
  const [toCalendar, setToCalendar] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const act = useAction();
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Plan my tasks</h2>
      <p className="mt-0.5 text-[13px] text-muted">
        JARVIS proposes times in your working hours around calendar events. Nothing changes until you apply it.
      </p>
      <Button className="mt-3" variant="outline" loading={act.busy === "propose"} onClick={() => void act.run("propose", async () => { setDone(null); setPlan(await productivity.propose(5)); })}>
        Propose a schedule
      </Button>
      <ErrorLine error={act.error} />
      {plan && (
        <div className="mt-4">
          <p className="text-[12px] text-muted">
            {plan.method} Working hours {plan.working_hours} ({plan.timezone}).{plan.calendar_note ? ` ${plan.calendar_note}` : ""}
          </p>
          {plan.placed.length === 0 ? (
            <p className="mt-2 text-sm text-ink-2">No open tasks to place.</p>
          ) : (
            <ul className="mt-2 divide-y divide-border">
              {plan.placed.map((p) => (
                <li key={p.task_id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                  <span className="w-40 shrink-0 text-ink-2 tabular-nums">{when(p.start)}</span>
                  <span className="min-w-0 flex-1 text-ink">{p.title}</span>
                  <span className="text-[12px] text-muted">
                    {p.minutes} min{p.estimated ? " (assumed)" : ""}
                  </span>
                  {p.late && <Badge tone="danger">After its due date</Badge>}
                </li>
              ))}
            </ul>
          )}
          {plan.unplaced.map((u) => (
            <p key={u.task_id} className="mt-1 text-[13px] text-warning">
              {u.title}: {u.reason}
            </p>
          ))}
          {plan.placed.length > 0 && (
            <div className="mt-3 space-y-3">
              {calendar.connected && <Switch checked={toCalendar} onChange={setToCalendar} label="Also add them to Google Calendar" description="As events without guests; nobody is emailed." />}
              <Button
                loading={act.busy === "apply"}
                onClick={() =>
                  void act.run("apply", async () => {
                    const r = await productivity.apply(plan.placed.map((p) => ({ task_id: p.task_id, start: p.start, end: p.end })), toCalendar && calendar.connected);
                    setDone(`${r.scheduled.length} task(s) scheduled${r.added_to_calendar ? " and added to your calendar" : ""}.`);
                    setPlan(null);
                    onApplied();
                  })
                }
              >
                Apply this schedule
              </Button>
            </div>
          )}
        </div>
      )}
      {done && (
        <p role="status" className="mt-3 text-sm text-success">
          {done}
        </p>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ calendar

function CalendarSetup({ status }: { status: CalendarStatus }) {
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Set up Google Calendar</h2>
      <p className="mt-1 text-sm text-ink-2">{status.setup_note}</p>
      <ol className="mt-3 list-decimal space-y-1.5 pl-5 text-sm text-ink-2">
        <li>In Google Cloud Console, open the project of the OAuth client you made for Gmail and enable the Google Calendar API.</li>
        <li>
          On that OAuth client, add the redirect URI <code className="font-mono text-[13px] text-ink">{status.redirect_uri}</code>.
        </li>
        <li>Restart JARVIS and press Connect Google Calendar here.</li>
      </ol>
    </Panel>
  );
}

function CalendarPanel({ status, onStatus }: { status: CalendarStatus; onStatus: () => void }) {
  const events = useAsync(() => (status.connected ? productivity.events() : Promise.resolve([])), [status.connected]);
  const [form, setForm] = useState({ summary: "", start: "", end: "", location: "", guests: "", notify: false });
  const [confirmDisconnect, setConfirmDisconnect] = useState(false);
  const [deleting, setDeleting] = useState<{ id: string; summary: string; attendees: number } | null>(null);
  const act = useAction();

  if (!status.configured) return <CalendarSetup status={status} />;
  if (!status.connected) {
    return (
      <Panel>
        <h2 className="text-lg font-semibold text-ink">{status.needs_reconnect ? "Reconnect Google Calendar" : "Connect Google Calendar"}</h2>
        {status.needs_reconnect && <p className="mt-1 text-sm text-warning">Google no longer accepts JARVIS&apos;s calendar access. Connect again to continue.</p>}
        <ul className="mt-3 space-y-1 text-sm text-ink-2">
          <li>JARVIS asks only for calendar events (not calendar settings or sharing), on your primary calendar.</li>
          <li>It reads events for your briefing and schedule, and adds events you or an approved agent ask for.</li>
          <li>Guests are emailed only when you choose to notify them; an agent inviting anyone needs your approval.</li>
          <li>Disconnect at any time: access is revoked at Google.</li>
        </ul>
        <Button className="mt-4" loading={act.busy === "connect"} onClick={() => void act.run("connect", async () => window.location.assign((await productivity.connect()).url))}>
          <CalendarCheck className="size-4" aria-hidden /> Connect Google Calendar
        </Button>
        <ErrorLine error={act.error} />
      </Panel>
    );
  }

  const guests = form.guests.split(/[,\s]+/).filter(Boolean);
  const problem = eventProblem({ summary: form.summary, start: form.start, end: form.end, attendees: guests });
  return (
    <Panel>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-lg font-semibold text-ink">
          <CalendarDays className="size-5" aria-hidden /> Next 7 days
        </h2>
        <Button variant="ghost" onClick={() => setConfirmDisconnect(true)}>
          <Unplug className="size-4" aria-hidden /> Disconnect
        </Button>
      </div>
      <p className="text-[12px] text-muted">
        {status.email} · {status.calendar_timezone ?? "time zone not given"}
      </p>
      {events.status === "loading" ? (
        <Skeleton className="mt-3 h-24" />
      ) : events.status === "error" ? (
        <Alert requestId={events.error.requestId}>{events.error.message}</Alert>
      ) : events.data.length === 0 ? (
        <p className="mt-3 text-sm text-ink-2">No events in the next 7 days.</p>
      ) : (
        <ul className="mt-2 divide-y divide-border">
          {events.data.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
              <span className="w-40 shrink-0 text-ink-2 tabular-nums">{e.all_day ? `${when(e.start, true)} · all day` : when(e.start)}</span>
              <span className="min-w-0 flex-1 text-ink">
                {e.summary}
                {e.location && <span className="text-[12px] text-muted"> · {e.location}</span>}
              </span>
              {e.attendees > 0 && <span className="text-[12px] text-muted">{e.attendees} guest(s)</span>}
              {e.created_by_jarvis && <Badge>Added by JARVIS</Badge>}
              <Button variant="ghost" aria-label={`Delete event “${e.summary}”`} onClick={() => setDeleting({ id: e.id, summary: e.summary, attendees: e.attendees })}>
                <Trash2 className="size-4" aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      )}
      <form
        className="mt-4 grid gap-3 border-t border-border pt-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (problem) return;
          void act.run("event", async () => {
            await productivity.createEvent({
              summary: form.summary,
              start: localInputToIso(form.start),
              end: localInputToIso(form.end),
              location: form.location,
              attendees: guests,
              notify_guests: form.notify && guests.length > 0,
            });
            setForm({ summary: "", start: "", end: "", location: "", guests: "", notify: false });
            void events.reload();
          });
        }}
      >
        <h3 className="text-sm font-semibold text-ink">Add an event</h3>
        <TextField label="Title" value={form.summary} onChange={(e) => setForm({ ...form, summary: e.target.value })} required />
        <div className="grid gap-3 sm:grid-cols-2">
          <TextField label="Starts" type="datetime-local" value={form.start} onChange={(e) => setForm({ ...form, start: e.target.value })} required />
          <TextField label="Ends" type="datetime-local" value={form.end} onChange={(e) => setForm({ ...form, end: e.target.value })} required />
        </div>
        <TextField label="Place (optional)" value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} />
        <TextField label="Guests (optional)" hint="Email addresses, separated by commas." value={form.guests} onChange={(e) => setForm({ ...form, guests: e.target.value })} />
        {guests.length > 0 && (
          <Switch checked={form.notify} onChange={(v) => setForm({ ...form, notify: v })} label="Email the guests an invitation" description="Off: the event is added without Google emailing anyone." />
        )}
        {form.summary && form.start && form.end && problem && <p className="text-[13px] text-danger">{problem}</p>}
        <div>
          <Button type="submit" variant="outline" disabled={!!problem} loading={act.busy === "event"}>
            <Plus className="size-4" aria-hidden /> Add to calendar
          </Button>
        </div>
      </form>
      <ErrorLine error={act.error} />
      {deleting && (
        <ConfirmDialog
          title="Delete this event?"
          confirmLabel="Delete event"
          busy={act.busy === "delete"}
          onCancel={() => setDeleting(null)}
          onConfirm={() =>
            void act.run("delete", async () => {
              await productivity.deleteEvent(deleting.id);
              setDeleting(null);
              void events.reload();
            })
          }
        >
          “{deleting.summary}” is removed from your Google Calendar.{deleting.attendees > 0 ? " Its guests are not emailed." : ""}
        </ConfirmDialog>
      )}
      {confirmDisconnect && (
        <ConfirmDialog
          title="Disconnect Google Calendar?"
          confirmLabel="Disconnect"
          busy={act.busy === "disconnect"}
          onCancel={() => setConfirmDisconnect(false)}
          onConfirm={() =>
            void act.run("disconnect", async () => {
              await productivity.disconnect();
              setConfirmDisconnect(false);
              onStatus();
            })
          }
        >
          JARVIS&apos;s access is revoked at Google. Your events stay in your calendar.
        </ConfirmDialog>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ automations

function AutomationsPanel({ initial }: { initial: Prefs }) {
  const [p, setP] = useState<Prefs>(initial);
  const [saved, setSaved] = useState<string | null>(null);
  const act = useAction();
  const save = (next: Partial<Prefs>) =>
    void act.run("save", async () => {
      const r = await productivity.savePrefs(next);
      setP(r);
      setSaved("Saved.");
    });
  const plan = automationText(p);
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Working hours and automations</h2>
      <p className="mt-0.5 text-[13px] text-muted">
        Automations are off until you turn them on. They only create JARVIS notifications; they never email, message or
        change anything outside JARVIS.
      </p>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <TextField label="Work starts" type="time" value={p.work_start} onChange={(e) => setP({ ...p, work_start: e.target.value })} onBlur={() => save({ work_start: p.work_start })} />
        <TextField label="Work ends" type="time" value={p.work_end} onChange={(e) => setP({ ...p, work_end: e.target.value })} onBlur={() => save({ work_end: p.work_end })} />
      </div>
      <fieldset className="mt-3">
        <legend className="text-[13px] font-medium text-ink-2">Working days</legend>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {DAY_NAMES.map((d, i) => {
            const on = p.work_days.includes(i);
            return (
              <button
                key={d}
                type="button"
                aria-pressed={on}
                onClick={() => save({ work_days: on ? p.work_days.filter((x) => x !== i) : [...p.work_days, i].sort() })}
                className={`h-8 rounded-full border px-3 text-[13px] ${on ? "border-accent bg-accent-soft text-accent" : "border-border text-muted"}`}
              >
                {d}
              </button>
            );
          })}
        </div>
      </fieldset>
      <div className="mt-5 space-y-4 border-t border-border pt-4">
        <Switch checked={p.daily_briefing} onChange={(v) => save({ daily_briefing: v })} label="Daily briefing" description={`A notification each day after ${p.briefing_time}.`} />
        <Switch checked={p.weekly_summary} onChange={(v) => save({ weekly_summary: v })} label="Weekly summary" description={`Every ${DAY_NAMES[p.weekly_day]} after ${p.weekly_time}.`} />
        <Switch checked={p.deadline_alerts} onChange={(v) => save({ deadline_alerts: v })} label="Deadline alerts" description={`Anything due in the next ${p.deadline_days} day(s), once a day.`} />
        <p className="text-[12px] text-muted">
          If a briefing or deadline monitor is on in <a href="/proactive" className="text-accent underline underline-offset-2">Proactive</a>, it sends these instead, so you never get both. Quiet hours hold all of them.
        </p>
        <div className="grid gap-3 sm:grid-cols-3">
          <TextField label="Briefing time" type="time" value={p.briefing_time} onChange={(e) => setP({ ...p, briefing_time: e.target.value })} onBlur={() => save({ briefing_time: p.briefing_time })} />
          <label className="text-[13px] font-medium text-ink-2">
            Weekly summary day
            <select className={`${SELECT} mt-1.5`} value={p.weekly_day} onChange={(e) => save({ weekly_day: Number(e.target.value) })}>
              {DAY_NAMES.map((d, i) => (
                <option key={d} value={i}>
                  {d}
                </option>
              ))}
            </select>
          </label>
          <TextField label="Alert days ahead" type="number" min={1} max={14} value={p.deadline_days} onChange={(e) => setP({ ...p, deadline_days: Number(e.target.value) })} onBlur={() => save({ deadline_days: p.deadline_days })} />
        </div>
      </div>
      <p className="mt-4 text-[13px] text-ink-2" role="status">
        {plan.length ? `Will run: ${plan.join(" ")}` : "No automations are on."} {saved && act.busy === null ? saved : ""}
      </p>
      <ErrorLine error={act.error} />
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------- view

export function ProductivityView() {
  const overview = useAsync(() => productivity.overview(), []);
  const [banner] = useState(() =>
    typeof window === "undefined" ? null : calendarOutcome(new URLSearchParams(window.location.search).get("calendar")),
  );
  const [version, setVersion] = useState(0);
  const [erase, setErase] = useState(false);
  const [phrase, setPhrase] = useState("");
  const act = useAction();

  useEffect(() => {
    if (window.location.search.includes("calendar=")) window.history.replaceState(null, "", "/productivity");
  }, []);

  if (overview.status === "loading") return <Skeleton className="h-96" />;
  if (overview.status === "error") return <Alert requestId={overview.error.requestId}>{overview.error.message}</Alert>;
  const ov = overview.data;
  const bump = () => {
    setVersion((v) => v + 1);
    void overview.reload();
  };

  return (
    <div>
      <PageHeader
        title="Productivity"
        description={`${ov.open_tasks} open task(s)${ov.overdue_tasks ? `, ${ov.overdue_tasks} overdue` : ""} · ${ov.active_reminders} reminder(s) · ${ov.timezone}`}
      />
      {banner && (
        <div
          role="status"
          className={`mb-4 rounded-[var(--radius-md)] border px-3.5 py-2.5 text-sm ${banner.tone === "success" ? "border-success/40 bg-success/10" : "border-warning/40 bg-warning/10"} text-ink`}
        >
          {banner.text}
        </div>
      )}
      <div className="grid gap-6 xl:grid-cols-2">
        <div className="space-y-6">
          <BriefingPanel key={`b${version}`} />
          <TasksPanel onChange={bump} reloadKey={version} />
          <SchedulePanel calendar={ov.calendar} onApplied={bump} />
        </div>
        <div className="space-y-6">
          <CalendarPanel status={ov.calendar} onStatus={bump} />
          <DeadlinesPanel key={`d${version}`} />
          <RemindersPanel />
          <AutomationsPanel initial={ov.prefs} />
        </div>
      </div>
      <div className="mt-8">
        {ov.open_tasks === 0 && ov.active_reminders === 0 && !ov.calendar.connected ? (
          <EmptyState icon={<ListTodo className="size-6" />} title="Nothing planned yet">
            Add a task or a reminder, or connect Google Calendar to see your day in the briefing.
          </EmptyState>
        ) : null}
        <Button variant="ghost" className="mt-4 text-danger" onClick={() => setErase(true)}>
          Erase all productivity data
        </Button>
      </div>
      {erase && (
        <ConfirmDialog
          title="Erase all productivity data?"
          confirmLabel="Erase"
          busy={act.busy === "erase"}
          confirmDisabled={phrase !== ERASE_PHRASE}
          onCancel={() => {
            setErase(false);
            setPhrase("");
          }}
          onConfirm={() =>
            void act.run("erase", async () => {
              await productivity.erase();
              setErase(false);
              setPhrase("");
              bump();
            })
          }
        >
          <p>Every task, reminder and preference is deleted and Google Calendar is disconnected. Your calendar events stay in Google. This cannot be undone.</p>
          <div className="mt-3">
            <TextField label={`Type ${ERASE_PHRASE} to confirm`} value={phrase} onChange={(e) => setPhrase(e.target.value)} />
          </div>
        </ConfirmDialog>
      )}
      <ErrorLine error={act.error} />
    </div>
  );
}
