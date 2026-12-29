"use client";

import { useEffect, useState } from "react";
import { LogOut, Monitor, ShieldCheck } from "lucide-react";
import { JarvisOrb, ORB_LABELS, ORB_STATES, type OrbState } from "@/components/orb/jarvis-orb";
import { Alert, Badge, Button, PageHeader, Panel, Segmented, Skeleton, Switch, TextField } from "@/components/ui";
import { ApiError, sessions, settings, system, type SessionInfo, type UserSettings } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { absoluteTime, describeUserAgent, relativeTime } from "@/lib/format";
import { useMotionPrefs } from "@/lib/motion-prefs";
import { useTheme } from "@/lib/theme";
import { useAsync } from "@/lib/use-async";
import { ModelsSection } from "@/components/settings/models-section";
import { PhonesSection } from "@/components/settings/phones-section";
import { ReliabilitySection } from "@/components/settings/reliability-section";
import { VoiceSection } from "@/components/settings/voice-section";

function Section({ title, description, children }: { title: string; description?: string; children: React.ReactNode }) {
  return (
    <Panel className="grid gap-6 md:grid-cols-[220px_1fr]">
      <div>
        <h2 className="text-sm font-semibold text-ink">{title}</h2>
        {description && <p className="mt-1 text-[13px] text-muted">{description}</p>}
      </div>
      <div className="space-y-5">{children}</div>
    </Panel>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <span className="text-sm font-medium text-ink">{label}</span>
      {children}
    </div>
  );
}

function OrbPreview() {
  const [state, setState] = useState<OrbState>("idle");
  return (
    <div className="flex flex-col items-center gap-4 rounded-[var(--radius-md)] border border-border bg-bg-elevated p-5 sm:flex-row">
      <JarvisOrb state={state} size={140} label={`Visualiser preview: ${ORB_LABELS[state]}`} />
      <div>
        <p className="text-sm font-medium text-ink">Visualiser preview</p>
        <p className="mt-0.5 text-[13px] text-muted">How JARVIS looks in each state. Preview only.</p>
        <div className="mt-3 flex flex-wrap gap-1.5" role="radiogroup" aria-label="Preview state">
          {ORB_STATES.map((s) => (
            <button
              key={s}
              type="button"
              role="radio"
              aria-checked={state === s}
              onClick={() => setState(s)}
              className={
                state === s
                  ? "rounded-full border border-accent bg-accent-soft px-2.5 py-1 text-xs text-ink"
                  : "rounded-full border border-border px-2.5 py-1 text-xs text-muted hover:text-ink"
              }
            >
              {ORB_LABELS[s]}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

function Sessions() {
  const list = useAsync(() => sessions.list());
  const [revoking, setRevoking] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const revoke = async (s: SessionInfo) => {
    setRevoking(s.id);
    setError(null);
    try {
      await sessions.revoke(s.id);
      await list.reload();
    } catch (e) {
      setError(e instanceof ApiError ? e : null);
    } finally {
      setRevoking(null);
    }
  };

  if (list.status === "loading") return <Skeleton className="h-24" />;
  if (list.status === "error") return <Alert requestId={list.error.requestId}>{list.error.message}</Alert>;
  return (
    <>
      {error && <Alert requestId={error.requestId}>{error.message}</Alert>}
      <ul className="divide-y divide-border rounded-[var(--radius-md)] border border-border">
        {list.data.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div className="flex min-w-0 items-center gap-3">
              <Monitor className="size-4 shrink-0 text-muted" aria-hidden />
              <div className="min-w-0">
                <p className="flex items-center gap-2 text-sm text-ink">
                  {describeUserAgent(s.user_agent)}
                  {s.current && <Badge tone="accent">This device</Badge>}
                </p>
                <p className="text-xs text-muted" title={absoluteTime(s.created_at)}>
                  Signed in {relativeTime(s.created_at)}
                  {s.ip ? ` · ${s.ip}` : ""}
                </p>
              </div>
            </div>
            {!s.current && (
              <Button
                variant="danger"
                className="h-8 px-3 text-xs"
                onClick={() => void revoke(s)}
                loading={revoking === s.id}
                aria-label={`Sign out ${describeUserAgent(s.user_agent)}, signed in ${relativeTime(s.created_at)}`}
              >
                Sign out
              </Button>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

export default function SettingsPage() {
  const { user, signOutEverywhere } = useAuth();
  const { setPref: setTheme } = useTheme();
  const { setPref: setMotion } = useMotionPrefs();
  const remote = useAsync(() => settings.get());
  const info = useAsync(() => system.info());
  const [draft, setDraft] = useState<UserSettings | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- seed the editable copy once loaded
    if (remote.status === "ready") setDraft(remote.data);
  }, [remote.status, remote.data]);

  const save = async (changes: Partial<UserSettings>, key: string): Promise<boolean> => {
    if (!draft) return false;
    const previous = draft;
    setDraft({ ...draft, ...changes });
    setSaving(key);
    setError(null);
    setSaved(false);
    try {
      const next = await settings.patch(changes);
      setDraft(next);
      setSaved(true);
      return true;
    } catch (e) {
      setDraft(previous);
      setError(e instanceof ApiError ? e : null);
      return false;
    } finally {
      setSaving(null);
    }
  };

  return (
    <>
      <PageHeader
        title="Settings"
        description="Preferences are stored on your JARVIS server, so every device you sign in from uses them."
      />
      <div aria-live="polite" className="sr-only">
        {saving ? "Saving…" : saved ? "Saved" : ""}
      </div>
      {error && (
        <div className="mb-4">
          <Alert requestId={error.requestId}>{error.message}</Alert>
        </div>
      )}

      <div className="space-y-6">
        <Section title="Appearance" description="Theme, motion and density.">
          {!draft ? (
            <Skeleton className="h-28" />
          ) : (
            <>
              <Row label="Theme">
                <Segmented
                  label="Theme"
                  value={draft.theme}
                  onChange={(v) => {
                    setTheme(v);
                    void save({ theme: v }, "theme");
                  }}
                  options={[
                    { value: "dark", label: "Dark" },
                    { value: "light", label: "Light" },
                    { value: "system", label: "System" },
                  ]}
                />
              </Row>
              <Row label="Reduce motion">
                <Segmented
                  label="Reduce motion"
                  value={draft.reduced_motion}
                  onChange={(v) => {
                    setMotion(v);
                    void save({ reduced_motion: v }, "motion");
                  }}
                  options={[
                    { value: "system", label: "Follow system" },
                    { value: "on", label: "On" },
                    { value: "off", label: "Off" },
                  ]}
                />
              </Row>
              <OrbPreview />
            </>
          )}
        </Section>

        <Section title="Assistant" description="How JARVIS addresses itself and keeps time.">
          {!draft ? (
            <Skeleton className="h-28" />
          ) : (
            <form
              className="grid gap-4 sm:grid-cols-2"
              onSubmit={(e) => {
                e.preventDefault();
                void save({ assistant_name: draft.assistant_name.trim(), timezone: draft.timezone }, "assistant");
              }}
            >
              <TextField
                label="Assistant name"
                value={draft.assistant_name}
                maxLength={40}
                required
                onChange={(e) => setDraft({ ...draft, assistant_name: e.target.value })}
              />
              <TextField
                label="Time zone"
                value={draft.timezone}
                maxLength={64}
                hint="IANA name, for example Asia/Kolkata"
                onChange={(e) => setDraft({ ...draft, timezone: e.target.value })}
              />
              <div className="sm:col-span-2">
                <Button type="submit" variant="outline" loading={saving === "assistant"}>
                  Save
                </Button>
              </div>
            </form>
          )}
        </Section>

        <Section
          title="Voice"
          description="Talk to JARVIS and hear replies. Speech is processed on your JARVIS server, never sent elsewhere."
        >
          {!draft ? (
            <Skeleton className="h-28" />
          ) : (
            <VoiceSection
              value={{
                speak_replies: draft.speak_replies,
                voice_auto_send: draft.voice_auto_send,
                wake_word_enabled: draft.wake_word_enabled,
              }}
              onSave={(changes) => save(changes, "voice")}
            />
          )}
        </Section>

        <Section
          title="Models"
          description="Which language model answers, and what to try when it is unavailable. Cloud models need your own API key in the .env file."
        >
          {!draft ? (
            <Skeleton className="h-28" />
          ) : (
            <ModelsSection
              value={{ default_model: draft.default_model, fallback_models: draft.fallback_models }}
              saving={saving === "models"}
              onSave={(changes) => void save(changes, "models")}
            />
          )}
        </Section>

        <Section
          title="Reliability"
          description="What JARVIS does when something fails: paused model providers, resumed agent runs, service health."
        >
          <ReliabilitySection />
        </Section>

        <Section title="Notifications" description="When JARVIS may interrupt you.">
          {!draft ? (
            <Skeleton className="h-28" />
          ) : (
            <>
              <Switch
                label="Quiet hours"
                description={`Hold non-urgent notifications between ${draft.quiet_hours.start} and ${draft.quiet_hours.end}. Used by proactive features from Phase 18.`}
                checked={draft.quiet_hours.enabled}
                disabled={saving === "quiet"}
                onChange={(v) => void save({ quiet_hours: { ...draft.quiet_hours, enabled: v } }, "quiet")}
              />
              {draft.quiet_hours.enabled && (
                <div className="flex flex-wrap gap-4">
                  {(["start", "end"] as const).map((k) => (
                    <label key={k} className="flex flex-col gap-1.5 text-[13px] font-medium text-ink-2">
                      {k === "start" ? "From" : "Until"}
                      <input
                        type="time"
                        value={draft.quiet_hours[k]}
                        onChange={(e) =>
                          void save({ quiet_hours: { ...draft.quiet_hours, [k]: e.target.value } }, "quiet")
                        }
                        className="h-10 rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3 text-sm text-ink"
                      />
                    </label>
                  ))}
                </div>
              )}
            </>
          )}
        </Section>

        <Section title="Phones" description="Pair the JARVIS app on your phone. Each phone can be removed here.">
          <PhonesSection />
        </Section>

        <Section title="Sessions" description="Devices currently signed in to your account.">
          <Sessions />
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
            <p className="text-[13px] text-muted">Lost a device? End every session, including this one.</p>
            <Button variant="danger" onClick={() => void signOutEverywhere()}>
              <LogOut className="size-4" aria-hidden />
              Sign out everywhere
            </Button>
          </div>
        </Section>

        <Section title="About" description="This installation.">
          <dl className="grid gap-3 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-muted">Account</dt>
              <dd className="text-ink-2">{user?.email}</dd>
            </div>
            <div>
              <dt className="text-muted">Role</dt>
              <dd className="capitalize text-ink-2">{user?.role}</dd>
            </div>
            <div>
              <dt className="text-muted">Version</dt>
              <dd className="font-mono text-ink-2">{info.status === "ready" ? info.data.version : "…"}</dd>
            </div>
            <div>
              <dt className="text-muted">Database schema</dt>
              <dd className="truncate font-mono text-ink-2">
                {info.status === "ready" ? (info.data.migration_revision ?? "—") : "…"}
              </dd>
            </div>
          </dl>
          <p className="flex items-center gap-2 text-[13px] text-muted">
            <ShieldCheck className="size-4 text-success" aria-hidden />
            All services listen on this machine only. Your data stays local.
          </p>
        </Section>
      </div>
    </>
  );
}
