import { api } from "@/lib/api";

/**
 * Productivity (Phase 16, ADR 0017): Google Calendar, tasks, reminders, email-derived tasks, deadlines,
 * daily briefings, weekly summaries, scheduling, and automations that run only when the owner turns them on.
 */

export type CalendarStatus = {
  configured: boolean;
  connected: boolean;
  needs_reconnect: boolean;
  email: string | null;
  calendar_timezone: string | null;
  connected_at: string | null;
  last_error: string | null;
  scope: string;
  redirect_uri: string;
  setup_note: string | null;
};

export type CalEvent = {
  id: string;
  summary: string;
  start: string | null;
  end: string | null;
  all_day: boolean;
  location: string | null;
  description: string;
  attendees: number;
  status: string | null;
  html_link: string | null;
  created_by_jarvis: boolean;
};

export type TaskStatus = "open" | "doing" | "done";
export type TaskPriority = "low" | "normal" | "high";

export type Task = {
  id: string;
  title: string;
  notes: string;
  status: TaskStatus;
  priority: TaskPriority;
  due_on: string | null;
  overdue: boolean;
  estimate_minutes: number | null;
  project: string | null;
  source: string;
  source_ref: string | null;
  scheduled_start: string | null;
  scheduled_end: string | null;
  calendar_event_id: string | null;
  created_by: string;
  completed_at: string | null;
  created_at: string | null;
  created?: boolean;
};

export type Repeat = "none" | "daily" | "weekdays" | "weekly";

export type Reminder = {
  id: string;
  title: string;
  body: string;
  remind_at: string;
  repeat: Repeat;
  status: "active" | "done" | "cancelled";
  task_id: string | null;
  last_delivered_at: string | null;
  deliveries: number;
  created_by: string;
};

export type EmailSuggestion = {
  gmail_id: string;
  subject: string;
  from: string;
  received_at: string;
  due_on: string | null;
  suggested_title: string;
  reasons: string[];
  priority: TaskPriority;
};

export type DeadlineItem = {
  kind: "task" | "reminder" | "application_deadline" | "application_action" | "email_deadline";
  title: string;
  due_on: string;
  id: string;
  link: string;
  source: string;
  overdue: boolean;
  days_left: number;
  at?: string;
  from?: string;
  priority?: TaskPriority;
};

export type Deadlines = { today: string; until: string; items: DeadlineItem[]; overdue: number };

export type Briefing = {
  date: string;
  timezone: string;
  events: CalEvent[];
  calendar_note: string | null;
  tasks_due: Task[];
  overdue: Task[];
  scheduled: Task[];
  reminders: Reminder[];
  upcoming_deadlines: DeadlineItem[];
  needs_reply: { subject: string; from: string; gmail_id: string }[];
  unread_notifications: number;
  markdown: string;
  generated_by: "rules";
  note: string;
};

export type Weekly = {
  start: string;
  end: string;
  timezone: string;
  completed: Task[];
  created: number;
  open: number;
  overdue: Task[];
  events_this_week: number;
  events_next_week: number;
  calendar_note: string | null;
  applications_updated: number;
  upcoming: DeadlineItem[];
  markdown: string;
  generated_by: "rules";
};

export type Placed = {
  task_id: string;
  title: string;
  start: string;
  end: string;
  minutes: number;
  estimated: boolean;
  due_on: string | null;
  late: boolean;
  priority: TaskPriority;
};

export type Proposal = {
  timezone: string;
  days: number;
  working_hours: string;
  placed: Placed[];
  unplaced: { task_id: string; title: string; reason: string }[];
  busy_blocks: number;
  calendar_note: string | null;
  method: string;
};

export type Prefs = {
  work_start: string;
  work_end: string;
  work_days: number[];
  daily_briefing: boolean;
  briefing_time: string;
  weekly_summary: boolean;
  weekly_day: number;
  weekly_time: string;
  deadline_alerts: boolean;
  deadline_days: number;
};

export type Overview = {
  calendar: CalendarStatus;
  open_tasks: number;
  overdue_tasks: number;
  active_reminders: number;
  prefs: Prefs;
  timezone: string;
};

export type EventInput = {
  summary: string;
  start: string;
  end: string;
  description?: string;
  location?: string;
  attendees?: string[];
  notify_guests?: boolean;
};

export type TaskInput = {
  title: string;
  notes?: string;
  priority?: TaskPriority;
  due_on?: string | null;
  estimate_minutes?: number | null;
  project?: string | null;
};

export const ERASE_PHRASE = "ERASE PRODUCTIVITY DATA";
const P = "/api/v1/productivity";
const json = (body: unknown): RequestInit => ({ body: JSON.stringify(body) });

export const productivity = {
  overview: () => api<Overview>(`${P}/overview`),
  calendarStatus: () => api<CalendarStatus>(`${P}/calendar/status`),
  connect: () => api<{ url: string }>(`${P}/calendar/connect`, { method: "POST" }),
  disconnect: () => api<{ disconnected: boolean; revoked_at_google: boolean }>(`${P}/calendar/account`, { method: "DELETE" }),
  events: (start?: string, end?: string) => {
    const p = new URLSearchParams();
    if (start) p.set("start", start);
    if (end) p.set("end", end);
    const qs = p.toString();
    return api<CalEvent[]>(`${P}/calendar/events${qs ? `?${qs}` : ""}`);
  },
  createEvent: (body: EventInput) => api<CalEvent>(`${P}/calendar/events`, { method: "POST", ...json(body) }),
  deleteEvent: (id: string) =>
    api<void>(`${P}/calendar/events/${encodeURIComponent(id)}/delete`, { method: "POST", ...json({ confirm: true }) }),
  tasks: (status?: TaskStatus | "open") => api<Task[]>(`${P}/tasks${status ? `?status=${status}` : ""}`),
  createTask: (body: TaskInput) => api<Task>(`${P}/tasks`, { method: "POST", ...json(body) }),
  updateTask: (id: string, body: Partial<TaskInput> & { status?: TaskStatus; clear_schedule?: boolean }) =>
    api<Task>(`${P}/tasks/${id}`, { method: "PATCH", ...json(body) }),
  deleteTask: (id: string) => api<void>(`${P}/tasks/${id}`, { method: "DELETE" }),
  emailSuggestions: () => api<EmailSuggestion[]>(`${P}/tasks/from-email`),
  taskFromEmail: (gmail_id: string, title?: string) =>
    api<Task>(`${P}/tasks/from-email`, { method: "POST", ...json({ gmail_id, title: title ?? null }) }),
  reminders: (includeDone = false) => api<Reminder[]>(`${P}/reminders${includeDone ? "?include_done=true" : ""}`),
  createReminder: (body: { title: string; remind_at: string; body?: string; repeat?: Repeat }) =>
    api<Reminder>(`${P}/reminders`, { method: "POST", ...json(body) }),
  updateReminder: (id: string, body: { status?: Reminder["status"] }) =>
    api<Reminder>(`${P}/reminders/${id}`, { method: "PATCH", ...json(body) }),
  deleteReminder: (id: string) => api<void>(`${P}/reminders/${id}`, { method: "DELETE" }),
  briefing: (day?: string) => api<Briefing>(`${P}/briefing${day ? `?day=${day}` : ""}`),
  weekly: () => api<Weekly>(`${P}/weekly`),
  deadlines: (days = 14) => api<Deadlines>(`${P}/deadlines?days=${days}`),
  propose: (days = 5) => api<Proposal>(`${P}/schedule/propose?days=${days}`, { method: "POST" }),
  apply: (items: { task_id: string; start: string; end: string }[], add_to_calendar: boolean) =>
    api<{ scheduled: Task[]; added_to_calendar: boolean }>(`${P}/schedule/apply`, { method: "POST", ...json({ items, add_to_calendar }) }),
  prefs: () => api<Prefs>(`${P}/preferences`),
  savePrefs: (body: Partial<Prefs>) => api<Prefs>(`${P}/preferences`, { method: "PUT", ...json(body) }),
  erase: () => api<Record<string, number | boolean>>(`${P}/erase`, { method: "POST", ...json({ confirm: ERASE_PHRASE }) }),
};

export const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;

export const PRIORITY_TONE: Record<TaskPriority, "danger" | "neutral"> = { high: "danger", normal: "neutral", low: "neutral" };

export const SOURCE_LABEL: Record<string, string> = {
  owner: "You",
  agent: "An agent",
  email: "From email",
  career: "Career",
};

/** What the ?calendar= outcome of Google's redirect means, in the owner's words. */
export function calendarOutcome(code: string | null): { tone: "success" | "warning"; text: string } | null {
  switch (code) {
    case null:
    case "":
      return null;
    case "connected":
      return { tone: "success", text: "Google Calendar is connected. JARVIS can read and add events on your primary calendar." };
    case "denied":
      return { tone: "warning", text: "You cancelled on Google's screen, so nothing was connected." };
    case "scopes":
      return { tone: "warning", text: "Google did not grant calendar access. Connect again and leave the calendar box ticked." };
    case "no-refresh":
      return {
        tone: "warning",
        text: "Google did not give JARVIS lasting access. Remove JARVIS at myaccount.google.com → Security → Third-party access, then connect again.",
      };
    case "expired":
      return { tone: "warning", text: "That sign-in link expired or was already used. Press Connect Google Calendar again." };
    default:
      return { tone: "warning", text: "Connecting to Google failed. Please try again." };
  }
}

/** "Due today", "Due in 3 days", "3 days overdue"; never a guess when there is no date. */
export function dueText(daysLeft: number | null | undefined): string | null {
  if (daysLeft === null || daysLeft === undefined) return null;
  if (daysLeft < -1) return `${-daysLeft} days overdue`;
  if (daysLeft === -1) return "1 day overdue";
  if (daysLeft === 0) return "Due today";
  if (daysLeft === 1) return "Due tomorrow";
  return `Due in ${daysLeft} days`;
}

/** Days between today and an ISO date (yyyy-mm-dd), in the browser's calendar. */
export function daysUntil(iso: string | null, today: Date = new Date()): number | null {
  if (!iso) return null;
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  const a = Date.UTC(y, m - 1, d);
  const b = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((a - b) / 86_400_000);
}

/** A local date-time input value ("2027-01-04T15:00") as an ISO string with the browser's offset. */
export function localInputToIso(value: string): string {
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  const off = -d.getTimezoneOffset();
  const sign = off >= 0 ? "+" : "-";
  const pad = (n: number) => String(Math.floor(Math.abs(n))).padStart(2, "0");
  return `${value.length === 16 ? `${value}:00` : value}${sign}${pad(off / 60)}:${pad(off % 60)}`;
}

/** Why an event cannot be added yet, mirroring the API (the API decides; this explains). */
export function eventProblem(e: Pick<EventInput, "summary" | "start" | "end" | "attendees">): string | null {
  if (!e.summary.trim()) return "Give the event a title.";
  if (!e.start || !e.end) return "Choose a start and an end.";
  if (new Date(e.end).getTime() <= new Date(e.start).getTime()) return "The event must end after it starts.";
  const bad = (e.attendees ?? []).find((a) => !/^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i.test(a.trim()));
  if (bad) return `“${bad}” is not an email address.`;
  return null;
}

/** "Every weekday at 08:00": the automation in words, so the owner sees exactly what will run. */
export function automationText(p: Prefs): string[] {
  const out: string[] = [];
  if (p.daily_briefing) out.push(`A briefing notification every day after ${p.briefing_time}.`);
  if (p.weekly_summary) out.push(`A weekly summary every ${DAY_NAMES[p.weekly_day] ?? "week"} after ${p.weekly_time}.`);
  if (p.deadline_alerts) out.push(`A deadline alert each day for anything due in the next ${p.deadline_days} day(s).`);
  return out;
}
