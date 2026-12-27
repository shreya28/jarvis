"use client";

import { useCallback, useId, useState } from "react";
import { Briefcase, ExternalLink, FileText, Plus, RefreshCw, Search, Trash2, Upload } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, EmptyState, PageHeader, Panel, Segmented, Skeleton } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  DOC_LABEL,
  NOT_GIVEN,
  OUTCOMES,
  career,
  deadlineText,
  eligibilityTone,
  given,
  nextStages,
  outcomeLabel,
  scoreTone,
  splitList,
  stageLabel,
  stipendText,
  verifiedText,
  workModeText,
  type Analysis,
  type Application,
  type CareerDocument,
  type DocKind,
  type Match,
  type Opportunity,
  type Outcome,
  type Preferences,
  type Profile,
  type ProfileData,
  type Research,
  type Source,
  type Stage,
  type WorkMode,
} from "@/lib/career";
import { useAsync } from "@/lib/use-async";
import { cn } from "@/lib/cn";

const INPUT =
  "h-10 w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3.5 text-[15px] text-ink placeholder:text-muted focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";
const AREA = cn(INPUT, "h-auto min-h-[7rem] py-2.5 leading-relaxed");
const LABEL = "text-[13px] font-medium text-ink-2";

type Tab = "opportunities" | "applications" | "profile" | "boards" | "analyse";
const TABS: { value: Tab; label: string }[] = [
  { value: "opportunities", label: "Opportunities" },
  { value: "applications", label: "Applications" },
  { value: "profile", label: "Profile" },
  { value: "boards", label: "Job boards" },
  { value: "analyse", label: "Analyse a JD" },
];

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
  return { busy, error, run };
}

function Failure({ error }: { error: ApiError | null }) {
  if (!error) return null;
  return (
    <div className="mt-3">
      <Alert requestId={error.requestId}>{error.message}</Alert>
    </div>
  );
}

function Value({ children }: { children: string }) {
  return children === NOT_GIVEN ? <span className="text-muted italic">{children}</span> : <>{children}</>;
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[12px] uppercase tracking-wide text-muted">{label}</dt>
      <dd className="mt-0.5 text-sm text-ink">{children}</dd>
    </div>
  );
}

// ------------------------------------------------------------------------------------------ overview

function OverviewStrip({ reloadKey }: { reloadKey: number }) {
  const ov = useAsync(() => career.overview(), [reloadKey]);
  if (ov.status !== "ready" || !ov.data) return null;
  const d = ov.data;
  const active = d.stages.discover + d.stages.research + d.stages.match + d.stages.prepare + d.stages.review;
  return (
    <Panel className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm text-ink-2">
      <span>
        Profile: <strong className="text-ink">{d.profile_empty ? "not added" : d.profile_source === "linkedin_archive" ? "from LinkedIn export" : "added"}</strong>
      </span>
      <span>
        Job boards: <strong className="text-ink">{d.sources}</strong>
      </span>
      <span>
        Open roles: <strong className="text-ink">{d.open_roles}</strong>
      </span>
      <span>
        In progress: <strong className="text-ink">{active}</strong> · approved {d.stages.approve} · submitted {d.stages.submit + d.stages.track}
      </span>
      {d.deadlines.length > 0 && (
        <span>
          Next deadline:{" "}
          <strong className="text-ink">
            {d.deadlines[0].title} at {d.deadlines[0].company}, {deadlineText(d.deadlines[0].deadline)}
          </strong>
        </span>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ opportunities

function MatchBlock({ m }: { m: Match }) {
  return (
    <div className="mt-3 rounded-[var(--radius-md)] bg-bg-subtle p-3 text-sm">
      <p className="font-medium text-ink">Why it matches ({m.score}/100)</p>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-ink-2">
        {m.reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
        {m.eligibility.problems.map((p) => (
          <li key={p} className="text-danger">
            {p}
          </li>
        ))}
      </ul>
      {m.missing.length > 0 && (
        <p className="mt-1 text-ink-2">
          Skills it names that are not in your profile: {m.missing.join(", ")}. JARVIS never adds them for you.
        </p>
      )}
    </div>
  );
}

function OpportunityCard({ o, onTrack, onOpen, busy }: { o: Opportunity; onTrack: () => void; onOpen: () => void; busy: boolean }) {
  return (
    <li aria-label={`${o.title} at ${o.company}`}>
      <Panel>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="font-display text-lg text-ink">{o.title}</h3>
            <p className="text-sm text-ink-2">{o.company}</p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {o.match && <Badge tone={scoreTone(o.match.score)}>Match {o.match.score}</Badge>}
            {o.match && <Badge tone={eligibilityTone(o.match.eligibility)}>Eligibility: {o.match.eligibility.state}</Badge>}
            {o.stipend?.unpaid ? <Badge tone="warning">Unpaid</Badge> : o.stipend ? <Badge tone="success">Paid</Badge> : null}
            <Badge tone={o.verification.verified ? "accent" : "warning"}>{o.verification.verified ? "Verified source" : "Not verified"}</Badge>
            {o.status === "closed" && <Badge tone="danger">Closed</Badge>}
          </div>
        </div>
        <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          <Field label="Stipend">
            <Value>{stipendText(o.stipend)}</Value>
          </Field>
          <Field label="Location">
            <Value>{given(o.location)}</Value>
          </Field>
          <Field label="Work mode">
            <Value>{workModeText(o.work_mode)}</Value>
          </Field>
          <Field label="Duration">
            <Value>{given(o.duration)}</Value>
          </Field>
          <Field label="Deadline">
            <Value>{deadlineText(o.deadline)}</Value>
          </Field>
          <Field label="Skills required">
            <Value>{o.skills.length ? o.skills.join(", ") : NOT_GIVEN}</Value>
          </Field>
          <Field label="Eligibility">
            <Value>{o.eligibility.length ? o.eligibility.join(" ") : NOT_GIVEN}</Value>
          </Field>
          <Field label="Source">{verifiedText(o.verification)}</Field>
        </dl>
        {o.match && <MatchBlock m={o.match} />}
        <div className="mt-3 flex flex-wrap gap-2">
          {o.link ? (
            <a
              href={o.link}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border border-border px-3 text-sm text-ink hover:bg-bg-subtle"
            >
              <ExternalLink className="size-4" aria-hidden /> Official application page
            </a>
          ) : (
            <span className="text-sm text-muted italic">Official link not given</span>
          )}
          <Button variant="outline" onClick={onOpen}>
            Details and documents
          </Button>
          {o.application ? (
            <Badge tone="accent">Tracking: {stageLabel(o.application.stage)}</Badge>
          ) : (
            <Button variant="ghost" loading={busy} onClick={onTrack}>
              Track application
            </Button>
          )}
        </div>
      </Panel>
    </li>
  );
}

function DocumentEditor({ doc, onSaved, onRemoved }: { doc: CareerDocument; onSaved: () => void; onRemoved: () => void }) {
  const [body, setBody] = useState(doc.body);
  const [warnings, setWarnings] = useState<string[]>(doc.warnings ?? []);
  const { busy, error, run } = useAction();
  const id = useId();
  return (
    <div className="rounded-[var(--radius-md)] border border-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-medium text-ink">{doc.title}</h4>
        <Badge>{DOC_LABEL[doc.kind]}</Badge>
      </div>
      {doc.notes.length > 0 && (
        <ul className="mt-2 list-disc pl-5 text-[13px] text-ink-2">
          {doc.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      <label htmlFor={id} className={cn(LABEL, "mt-2 block")}>
        Text (edit the [CONFIRM: …] parts before you use it)
      </label>
      <textarea id={id} className={cn(AREA, "mt-1 min-h-[14rem] font-mono text-[13px]")} value={body} onChange={(e) => setBody(e.target.value)} />
      {warnings.length > 0 && (
        <p className="mt-2 text-sm text-warning" role="status">
          Check this: it {warnings.join("; ")}.
        </p>
      )}
      <div className="mt-2 flex flex-wrap gap-2">
        <Button
          loading={busy === "save"}
          onClick={() =>
            void run("save", async () => {
              const saved = await career.saveDocument({ ...doc, body });
              setWarnings(saved.warnings ?? []);
              onSaved();
            })
          }
        >
          Save
        </Button>
        <Button variant="ghost" onClick={() => void navigator.clipboard?.writeText(body)}>
          Copy
        </Button>
        <Button variant="ghost" loading={busy === "remove"} onClick={() => void run("remove", async () => { await career.removeDocument(doc.id); onRemoved(); })}>
          <Trash2 className="size-4" aria-hidden /> Remove
        </Button>
      </div>
      <Failure error={error} />
    </div>
  );
}

function ResearchBlock({ company }: { company: string }) {
  const [res, setRes] = useState<Research | null>(null);
  const { busy, error, run } = useAction();
  return (
    <div className="mt-4">
      <Button variant="outline" loading={busy === "research"} onClick={() => void run("research", async () => setRes(await career.research(company)))}>
        <Search className="size-4" aria-hidden /> Research {company}
      </Button>
      {res && (
        <div className="mt-3 text-sm text-ink-2">
          <p>
            {res.open_roles} open role{res.open_roles === 1 ? "" : "s"} on boards you follow ({res.internships} internship
            {res.internships === 1 ? "" : "s"}){res.locations.length > 0 && <> in {res.locations.join(", ")}</>}.
          </p>
          {res.summary ? (
            <blockquote className="mt-2 border-l-2 border-border pl-3">
              {res.summary.summary}{" "}
              {res.summary.url && (
                <a href={res.summary.url} target="_blank" rel="noopener noreferrer" className="text-accent underline">
                  Source: Wikipedia
                </a>
              )}
            </blockquote>
          ) : (
            <p className="mt-2 text-muted">{res.summary_note ?? "No Wikipedia article found for that name."}</p>
          )}
        </div>
      )}
      <Failure error={error} />
    </div>
  );
}

function OpportunityDetail({ id, onClose, onChange }: { id: string; onClose: () => void; onChange: () => void }) {
  const opp = useAsync(() => career.opportunity(id), [id]);
  const [docsKey, setDocsKey] = useState(0);
  const docs = useAsync(() => career.documents(id), [id, docsKey]);
  const { busy, error, run } = useAction();
  const kinds: Exclude<DocKind, "note">[] = ["resume", "cover_letter", "hr_message", "interview_prep"];
  if (opp.status === "loading") return <Skeleton className="h-40" />;
  if (opp.status === "error" || !opp.data) return <Alert>{opp.error?.message ?? "Could not load the role."}</Alert>;
  const o = opp.data;
  return (
    <Panel>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="font-display text-xl text-ink">
          {o.title} at {o.company}
        </h2>
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>
      {o.match && <MatchBlock m={o.match} />}
      <details className="mt-3">
        <summary className="cursor-pointer text-sm font-medium text-ink">Job description (from {o.verification.verified ? "the company's board" : "you"})</summary>
        <p className="mt-2 whitespace-pre-wrap text-sm text-ink-2">{o.description || NOT_GIVEN}</p>
      </details>
      <ResearchBlock company={o.company} />
      <h3 className="mt-5 font-medium text-ink">Prepare</h3>
      <p className="text-sm text-ink-2">
        Built only from your profile. Anything JARVIS does not know is left as [CONFIRM: …]. JARVIS never submits or sends anything.
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        {kinds.map((k) => (
          <Button
            key={k}
            variant="outline"
            loading={busy === k}
            onClick={() =>
              void run(k, async () => {
                await career.generate(id, k);
                setDocsKey((n) => n + 1);
                onChange();
              })
            }
          >
            <FileText className="size-4" aria-hidden /> {DOC_LABEL[k]}
          </Button>
        ))}
      </div>
      <Failure error={error} />
      <div className="mt-4 space-y-3">
        {docs.status === "ready" &&
          docs.data?.map((d) => (
            <DocumentEditor key={d.id} doc={d} onSaved={() => setDocsKey((n) => n + 1)} onRemoved={() => setDocsKey((n) => n + 1)} />
          ))}
      </div>
    </Panel>
  );
}

function OpportunitiesTab({ reloadKey, onChange }: { reloadKey: number; onChange: () => void }) {
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const [scope, setScope] = useState<"prefs" | "interns" | "all">("prefs");
  const [open, setOpen] = useState<string | null>(null);
  const internships = scope === "prefs" ? undefined : scope === "interns";
  const list = useAsync(() => career.opportunities({ q: applied, internships }), [applied, scope, reloadKey]);
  const { busy, error, run } = useAction();
  const searchId = useId();

  if (open) return <OpportunityDetail id={open} onClose={() => setOpen(null)} onChange={onChange} />;
  return (
    <div className="space-y-4">
      <Panel>
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            setApplied(query.trim());
          }}
        >
          <div className="min-w-[14rem] flex-1">
            <label htmlFor={searchId} className={LABEL}>
              Filter by title, company or place
            </label>
            <input id={searchId} className={cn(INPUT, "mt-1")} value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
          <Button type="submit" variant="outline">
            Filter
          </Button>
          <Segmented
            label="Which roles"
            value={scope}
            onChange={setScope}
            options={[
              { value: "prefs", label: "My preference" },
              { value: "interns", label: "Internships" },
              { value: "all", label: "All roles" },
            ]}
          />
        </form>
        {list.data && <p className="mt-2 text-[13px] text-muted">{list.data.ranking}</p>}
      </Panel>
      <Failure error={error} />
      {list.status === "loading" && <Skeleton className="h-32" />}
      {list.status === "error" && <Alert>{list.error?.message ?? "Could not load roles."}</Alert>}
      {list.status === "ready" && list.data && (
        <>
          {list.data.profile_empty && (
            <p className="text-sm text-warning">Add your profile first: matching and documents use only your own facts.</p>
          )}
          {list.data.items.length === 0 ? (
            <EmptyState icon={<Briefcase className="size-6" aria-hidden />} title="No roles yet">
              Follow a company&apos;s job board on the Job boards tab, or add a role you found yourself.
            </EmptyState>
          ) : (
            <ul className="space-y-3" aria-label="Ranked opportunities">
              {list.data.items.map((o) => (
                <OpportunityCard
                  key={o.id}
                  o={o}
                  busy={busy === o.id}
                  onOpen={() => setOpen(o.id)}
                  onTrack={() =>
                    void run(o.id, async () => {
                      await career.track(o.id);
                      list.reload();
                      onChange();
                    })
                  }
                />
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ applications

function ApplicationRow({ a, onChange }: { a: Application; onChange: () => void }) {
  const { busy, error, run } = useAction();
  const [next, setNext] = useState(a.next_action ?? "");
  const [nextOn, setNextOn] = useState(a.next_action_on ?? "");
  const stageId = useId();
  const outcomeId = useId();
  const nextId = useId();
  const dateId = useId();
  const o = a.opportunity;
  const save = (key: string, body: Parameters<typeof career.updateApplication>[1]) =>
    void run(key, async () => {
      await career.updateApplication(a.id, body);
      onChange();
    });
  return (
    <li aria-label={`Application: ${o?.title} at ${o?.company}`}>
      <Panel>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h3 className="font-display text-lg text-ink">{o?.title}</h3>
            <p className="text-sm text-ink-2">
              {o?.company} · deadline <Value>{deadlineText(o?.deadline ?? null)}</Value>
            </p>
          </div>
          <div className="flex gap-1.5">
            <Badge tone={a.stage === "approve" ? "success" : a.submitted_at ? "accent" : "neutral"}>{stageLabel(a.stage)}</Badge>
            {a.outcome && <Badge tone={a.outcome === "offer" ? "success" : a.outcome === "rejected" ? "danger" : "warning"}>{outcomeLabel(a.outcome)}</Badge>}
          </div>
        </div>
        {a.stage === "approve" && (
          <p className="mt-2 text-sm text-ink-2">
            Approved. Apply yourself on{" "}
            {o?.link ? (
              <a href={o.link} target="_blank" rel="noopener noreferrer" className="text-accent underline">
                the official page
              </a>
            ) : (
              "the company's careers page"
            )}
            , then mark it submitted.
          </p>
        )}
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <div>
            <label htmlFor={stageId} className={LABEL}>
              Move to
            </label>
            <select
              id={stageId}
              className={cn(INPUT, "mt-1 w-48")}
              value=""
              onChange={(e) => e.target.value && save("stage", { stage: e.target.value as Stage })}
            >
              <option value="">Choose a stage…</option>
              {nextStages(a).map((s) => (
                <option key={s} value={s}>
                  {s === "approve" ? "Approve (I reviewed it)" : s === "submit" ? "Submitted (I applied)" : stageLabel(s)}
                </option>
              ))}
            </select>
          </div>
          {a.submitted_at && (
            <div>
              <label htmlFor={outcomeId} className={LABEL}>
                Outcome
              </label>
              <select
                id={outcomeId}
                className={cn(INPUT, "mt-1 w-44")}
                value={a.outcome ?? ""}
                onChange={(e) => e.target.value && save("outcome", { outcome: e.target.value as Outcome })}
              >
                <option value="">Not yet</option>
                {OUTCOMES.map((x) => (
                  <option key={x} value={x}>
                    {outcomeLabel(x)}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="min-w-[12rem] flex-1">
            <label htmlFor={nextId} className={LABEL}>
              Next action
            </label>
            <input id={nextId} className={cn(INPUT, "mt-1")} value={next} onChange={(e) => setNext(e.target.value)} />
          </div>
          <div>
            <label htmlFor={dateId} className={LABEL}>
              By
            </label>
            <input id={dateId} type="date" className={cn(INPUT, "mt-1 w-44")} value={nextOn} onChange={(e) => setNextOn(e.target.value)} />
          </div>
          <Button variant="outline" loading={busy === "next"} onClick={() => save("next", { next_action: next, ...(nextOn ? { next_action_on: nextOn } : {}) })}>
            Save
          </Button>
          <Button variant="ghost" loading={busy === "remove"} onClick={() => void run("remove", async () => { await career.removeApplication(a.id); onChange(); })}>
            <Trash2 className="size-4" aria-hidden /> Stop tracking
          </Button>
        </div>
        {a.history.length > 0 && (
          <p className="mt-2 text-[12px] text-muted">
            {a.history.map((h) => `${stageLabel(h.stage)} (${h.by === "owner" ? "you" : h.by})`).join(" → ")}
          </p>
        )}
        <Failure error={error} />
      </Panel>
    </li>
  );
}

function ApplicationsTab({ reloadKey, onChange }: { reloadKey: number; onChange: () => void }) {
  const apps = useAsync(() => career.applications(), [reloadKey]);
  if (apps.status === "loading") return <Skeleton className="h-32" />;
  if (apps.status === "error") return <Alert>{apps.error?.message ?? "Could not load applications."}</Alert>;
  const items = apps.data ?? [];
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-2">
        Discover → Research → Match → Prepare → Review → Approve → Submit → Track. JARVIS can take an application up to Review; approving,
        applying and recording the outcome are yours.
      </p>
      {items.length === 0 ? (
        <EmptyState icon={<Briefcase className="size-6" aria-hidden />} title="No applications yet">
          Choose Track application on a role to start.
        </EmptyState>
      ) : (
        <ul className="space-y-3" aria-label="Applications">
          {items.map((a) => (
            <ApplicationRow key={`${a.id}-${a.updated_at}`} a={a} onChange={() => { void apps.reload(); onChange(); }} />
          ))}
        </ul>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ profile

function ProfileTab({ onChange }: { onChange: () => void }) {
  const prof = useAsync(() => career.profile(), []);
  if (prof.status === "loading") return <Skeleton className="h-40" />;
  if (prof.status === "error" || !prof.data) return <Alert>{prof.error?.message ?? "Could not load your profile."}</Alert>;
  return <ProfileForm initial={prof.data} onSaved={() => { void prof.reload(); onChange(); }} />;
}

function ProfileForm({ initial, onSaved }: { initial: Profile; onSaved: () => void }) {
  const [data, setData] = useState<ProfileData>(initial.data);
  const [skills, setSkills] = useState(initial.data.skills.join(", "));
  const [prefs, setPrefs] = useState<Preferences>(initial.preferences);
  const [roles, setRoles] = useState(initial.preferences.roles.join(", "));
  const [places, setPlaces] = useState(initial.preferences.locations.join(", "));
  const [notice, setNotice] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const ids = { file: useId(), name: useId(), headline: useId(), location: useId(), summary: useId(), skills: useId(), roles: useId(), places: useId(), stipend: useId() };
  const set = <K extends keyof ProfileData>(k: K, v: ProfileData[K]) => setData((d) => ({ ...d, [k]: v }));
  const toggleMode = (m: WorkMode) =>
    setPrefs((p) => ({ ...p, work_modes: p.work_modes.includes(m) ? p.work_modes.filter((x) => x !== m) : [...p.work_modes, m] }));

  return (
    <div className="space-y-4">
      <Panel>
        <h2 className="font-display text-lg text-ink">Import from LinkedIn</h2>
        <p className="mt-1 max-w-3xl text-sm text-ink-2">
          LinkedIn&apos;s API does not give profile or job data to personal apps, so JARVIS does not connect to LinkedIn. Instead, download your
          own data: LinkedIn → Settings &amp; Privacy → Data privacy → Get a copy of your data (choose the larger archive for positions and
          education). Choose the ZIP here. JARVIS reads only Profile, Positions, Education, Skills and Certifications, and never opens
          connections or messages.
        </p>
        <label htmlFor={ids.file} className={cn(LABEL, "mt-3 block")}>
          LinkedIn archive (.zip) or one of its CSV files
        </label>
        <input
          id={ids.file}
          type="file"
          accept=".zip,.csv"
          className="mt-1 block text-sm text-ink-2"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (!file) return;
            void run("import", async () => {
              const got = await career.importArchive(file);
              setData(got.data);
              setSkills(got.data.skills.join(", "));
              setNotice(`Imported: ${got.found?.join(", ") || "nothing new"}.`);
              onSaved();
            });
          }}
        />
        {busy === "import" && <p className="mt-2 text-sm text-ink-2">Reading…</p>}
        {notice && (
          <p className="mt-2 text-sm text-success" role="status">
            {notice}
          </p>
        )}
      </Panel>

      {initial.review.length > 0 && (
        <Panel>
          <h2 className="font-display text-lg text-ink">Suggestions</h2>
          <ul className="mt-2 space-y-1.5 text-sm">
            {initial.review.map((s) => (
              <li key={s.text}>
                <Badge tone={s.level === "high" ? "danger" : s.level === "medium" ? "warning" : "neutral"}>{s.level}</Badge>{" "}
                <span className="text-ink">{s.text}</span> <span className="text-ink-2">— {s.why}</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}

      <Panel>
        <h2 className="font-display text-lg text-ink">Your profile</h2>
        <p className="mt-1 text-sm text-ink-2">
          These are the only facts JARVIS uses in resumes and letters. About {initial.experience_years} years across your positions
          {initial.graduation_year ? `; graduating ${initial.graduation_year}` : ""}.
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor={ids.name} className={LABEL}>Name</label>
            <input id={ids.name} className={cn(INPUT, "mt-1")} value={data.name} onChange={(e) => set("name", e.target.value)} />
          </div>
          <div>
            <label htmlFor={ids.location} className={LABEL}>Location</label>
            <input id={ids.location} className={cn(INPUT, "mt-1")} value={data.location} onChange={(e) => set("location", e.target.value)} />
          </div>
          <div className="sm:col-span-2">
            <label htmlFor={ids.headline} className={LABEL}>Headline</label>
            <input id={ids.headline} className={cn(INPUT, "mt-1")} value={data.headline} onChange={(e) => set("headline", e.target.value)} />
          </div>
          <div className="sm:col-span-2">
            <label htmlFor={ids.summary} className={LABEL}>Summary</label>
            <textarea id={ids.summary} className={cn(AREA, "mt-1")} value={data.summary} onChange={(e) => set("summary", e.target.value)} />
          </div>
          <div className="sm:col-span-2">
            <label htmlFor={ids.skills} className={LABEL}>Skills you really have (comma separated)</label>
            <input id={ids.skills} className={cn(INPUT, "mt-1")} value={skills} onChange={(e) => setSkills(e.target.value)} />
          </div>
        </div>
        <EntryList
          title="Positions, internships and projects"
          items={data.positions}
          fields={[
            ["title", "Title"],
            ["company", "Organisation"],
            ["start", "Start"],
            ["end", "End (blank if current)"],
            ["description", "What you did (your own words)"],
          ]}
          blank={{ company: "", title: "", description: "", location: "", start: "", end: "" }}
          onChange={(items) => set("positions", items)}
        />
        <EntryList
          title="Education"
          items={data.education}
          fields={[
            ["school", "School or college"],
            ["degree", "Degree"],
            ["start", "Start"],
            ["end", "End or expected"],
          ]}
          blank={{ school: "", degree: "", start: "", end: "", notes: "" }}
          onChange={(items) => set("education", items)}
        />
      </Panel>

      <Panel>
        <h2 className="font-display text-lg text-ink">What you are looking for</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor={ids.roles} className={LABEL}>Roles (comma separated)</label>
            <input id={ids.roles} className={cn(INPUT, "mt-1")} value={roles} onChange={(e) => setRoles(e.target.value)} />
          </div>
          <div>
            <label htmlFor={ids.places} className={LABEL}>Locations (comma separated)</label>
            <input id={ids.places} className={cn(INPUT, "mt-1")} value={places} onChange={(e) => setPlaces(e.target.value)} />
          </div>
          <div>
            <label htmlFor={ids.stipend} className={LABEL}>Lowest stipend you would take (₹ a month)</label>
            <input
              id={ids.stipend}
              type="number"
              min={0}
              className={cn(INPUT, "mt-1")}
              value={prefs.min_stipend ?? ""}
              onChange={(e) => setPrefs((p) => ({ ...p, min_stipend: e.target.value ? Number(e.target.value) : null }))}
            />
          </div>
          <fieldset>
            <legend className={LABEL}>Work mode</legend>
            <div className="mt-2 flex gap-4 text-sm text-ink">
              {(["remote", "hybrid", "onsite"] as WorkMode[]).map((m) => (
                <label key={m} className="flex items-center gap-1.5">
                  <input type="checkbox" checked={prefs.work_modes.includes(m)} onChange={() => toggleMode(m)} /> {workModeText(m)}
                </label>
              ))}
            </div>
          </fieldset>
          <label className="flex items-center gap-2 text-sm text-ink">
            <input type="checkbox" checked={prefs.internships_only} onChange={(e) => setPrefs((p) => ({ ...p, internships_only: e.target.checked }))} />
            Show internships only
          </label>
        </div>
        <div className="mt-4">
          <Button
            loading={busy === "save"}
            onClick={() =>
              void run("save", async () => {
                await career.saveProfile({
                  data: { ...data, skills: splitList(skills) },
                  preferences: { ...prefs, roles: splitList(roles), locations: splitList(places) },
                });
                setNotice("Profile saved.");
                onSaved();
              })
            }
          >
            Save profile
          </Button>
        </div>
        <Failure error={error} />
      </Panel>
    </div>
  );
}

function EntryList<T extends Record<string, string>>({
  title,
  items,
  fields,
  blank,
  onChange,
}: {
  title: string;
  items: T[];
  fields: [keyof T & string, string][];
  blank: T;
  onChange: (items: T[]) => void;
}) {
  const base = useId();
  return (
    <fieldset className="mt-5">
      <legend className="font-medium text-ink">{title}</legend>
      <div className="mt-2 space-y-3">
        {items.map((item, i) => (
          <div key={i} className="grid gap-2 rounded-[var(--radius-md)] border border-border p-3 sm:grid-cols-2">
            {fields.map(([key, label]) => {
              const id = `${base}-${i}-${key}`;
              const long = key === "description";
              return (
                <div key={key} className={long ? "sm:col-span-2" : ""}>
                  <label htmlFor={id} className={LABEL}>
                    {label}
                  </label>
                  {long ? (
                    <textarea id={id} className={cn(AREA, "mt-1")} value={item[key]} onChange={(e) => onChange(items.map((x, j) => (j === i ? { ...x, [key]: e.target.value } : x)))} />
                  ) : (
                    <input id={id} className={cn(INPUT, "mt-1")} value={item[key]} onChange={(e) => onChange(items.map((x, j) => (j === i ? { ...x, [key]: e.target.value } : x)))} />
                  )}
                </div>
              );
            })}
            <div className="sm:col-span-2">
              <Button variant="ghost" onClick={() => onChange(items.filter((_, j) => j !== i))}>
                <Trash2 className="size-4" aria-hidden /> Remove
              </Button>
            </div>
          </div>
        ))}
      </div>
      <Button variant="ghost" className="mt-2" onClick={() => onChange([...items, { ...blank }])}>
        <Plus className="size-4" aria-hidden /> Add
      </Button>
    </fieldset>
  );
}

// ------------------------------------------------------------------------------------------ job boards

function BoardsTab({ onChange }: { onChange: () => void }) {
  const list = useAsync(() => career.sources(), []);
  const [board, setBoard] = useState("");
  const [provider, setProvider] = useState<"" | Source["provider"]>("");
  const [company, setCompany] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const ids = { board: useId(), provider: useId(), company: useId() };
  const done = () => {
    list.reload();
    onChange();
  };
  return (
    <div className="space-y-4">
      <Panel>
        <h2 className="font-display text-lg text-ink">Follow a company&apos;s job board</h2>
        <p className="mt-1 max-w-3xl text-sm text-ink-2">
          Many companies publish their openings on Greenhouse, Lever or Ashby. Paste the company&apos;s careers link (for example
          jobs.lever.co/company) and JARVIS reads the roles from that public board. Only these official boards are read; JARVIS does not
          scrape job sites.
        </p>
        <form
          className="mt-3 grid gap-3 sm:grid-cols-[2fr_1fr_1fr_auto] sm:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            void run("follow", async () => {
              const got = await career.follow(board.trim(), provider || undefined, company.trim());
              setNotice(`Following ${got.source.company}: ${got.open} open role${got.open === 1 ? "" : "s"}.`);
              setBoard("");
              setCompany("");
              done();
            });
          }}
        >
          <div>
            <label htmlFor={ids.board} className={LABEL}>Careers link or board name</label>
            <input id={ids.board} required className={cn(INPUT, "mt-1")} value={board} onChange={(e) => setBoard(e.target.value)} placeholder="https://jobs.lever.co/…" />
          </div>
          <div>
            <label htmlFor={ids.provider} className={LABEL}>Board (if you typed a name)</label>
            <select id={ids.provider} className={cn(INPUT, "mt-1")} value={provider} onChange={(e) => setProvider(e.target.value as typeof provider)}>
              <option value="">From the link</option>
              <option value="greenhouse">Greenhouse</option>
              <option value="lever">Lever</option>
              <option value="ashby">Ashby</option>
            </select>
          </div>
          <div>
            <label htmlFor={ids.company} className={LABEL}>Company name (optional)</label>
            <input id={ids.company} className={cn(INPUT, "mt-1")} value={company} onChange={(e) => setCompany(e.target.value)} />
          </div>
          <Button type="submit" loading={busy === "follow"}>
            Follow
          </Button>
        </form>
        {notice && (
          <p className="mt-2 text-sm text-success" role="status">
            {notice}
          </p>
        )}
        <Failure error={error} />
      </Panel>
      {list.status === "ready" && (list.data ?? []).length > 0 && (
        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display text-lg text-ink">Boards you follow</h2>
            <Button variant="outline" loading={busy === "all"} onClick={() => void run("all", async () => { await career.refreshAll(); done(); })}>
              <RefreshCw className="size-4" aria-hidden /> Refresh all
            </Button>
          </div>
          <ul className="mt-3 divide-y divide-border" aria-label="Followed job boards">
            {(list.data ?? []).map((s) => (
              <li key={s.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                <div>
                  <p className="font-medium text-ink">{s.company}</p>
                  <p className="text-ink-2">
                    {s.provider[0].toUpperCase() + s.provider.slice(1)} · {s.board} ·{" "}
                    {s.last_fetched_at ? `${s.last_count ?? 0} open, checked ${new Date(s.last_fetched_at).toLocaleString("en-IN")}` : "not checked yet"}
                  </p>
                  {s.last_error && <p className="text-warning">{s.last_error}</p>}
                </div>
                <div className="flex gap-2">
                  <Button variant="ghost" loading={busy === `r-${s.id}`} onClick={() => void run(`r-${s.id}`, async () => { await career.refresh(s.id); done(); })}>
                    <RefreshCw className="size-4" aria-hidden /> Refresh
                  </Button>
                  <Button variant="ghost" loading={busy === `d-${s.id}`} onClick={() => void run(`d-${s.id}`, async () => { await career.unfollow(s.id); done(); })}>
                    <Trash2 className="size-4" aria-hidden /> Unfollow
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      <ManualRole onChange={onChange} />
    </div>
  );
}

function ManualRole({ onChange }: { onChange: () => void }) {
  const [f, setF] = useState({ company: "", title: "", location: "", link: "", description: "" });
  const [notice, setNotice] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const base = useId();
  const fields: [keyof typeof f, string][] = [
    ["company", "Company"],
    ["title", "Position"],
    ["location", "Location"],
    ["link", "Official link"],
  ];
  return (
    <Panel>
      <h2 className="font-display text-lg text-ink">Add a role you found</h2>
      <p className="mt-1 text-sm text-ink-2">It is marked not verified, because JARVIS has not read it at the company&apos;s own board.</p>
      <form
        className="mt-3 grid gap-3 sm:grid-cols-2"
        onSubmit={(e) => {
          e.preventDefault();
          void run("add", async () => {
            const o = await career.addOpportunity({ ...f, location: f.location || undefined, link: f.link || undefined });
            setNotice(`Added ${o.title} at ${o.company}.`);
            setF({ company: "", title: "", location: "", link: "", description: "" });
            onChange();
          });
        }}
      >
        {fields.map(([k, label]) => (
          <div key={k}>
            <label htmlFor={`${base}-${k}`} className={LABEL}>
              {label}
            </label>
            <input
              id={`${base}-${k}`}
              required={k === "company" || k === "title"}
              className={cn(INPUT, "mt-1")}
              value={f[k]}
              onChange={(e) => setF((x) => ({ ...x, [k]: e.target.value }))}
            />
          </div>
        ))}
        <div className="sm:col-span-2">
          <label htmlFor={`${base}-d`} className={LABEL}>
            Job description
          </label>
          <textarea id={`${base}-d`} className={cn(AREA, "mt-1")} value={f.description} onChange={(e) => setF((x) => ({ ...x, description: e.target.value }))} />
        </div>
        <div>
          <Button type="submit" variant="outline" loading={busy === "add"}>
            <Upload className="size-4" aria-hidden /> Add role
          </Button>
        </div>
      </form>
      {notice && (
        <p className="mt-2 text-sm text-success" role="status">
          {notice}
        </p>
      )}
      <Failure error={error} />
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ analyse

function AnalyseTab() {
  const [text, setText] = useState("");
  const [title, setTitle] = useState("");
  const [res, setRes] = useState<(Analysis & { match: Match }) | null>(null);
  const { busy, error, run } = useAction();
  const ids = { title: useId(), text: useId() };
  return (
    <div className="space-y-4">
      <Panel>
        <h2 className="font-display text-lg text-ink">Analyse a job description</h2>
        <form
          className="mt-3 space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            void run("analyse", async () => setRes(await career.analyze(text, title)));
          }}
        >
          <div>
            <label htmlFor={ids.title} className={LABEL}>Position (optional)</label>
            <input id={ids.title} className={cn(INPUT, "mt-1")} value={title} onChange={(e) => setTitle(e.target.value)} />
          </div>
          <div>
            <label htmlFor={ids.text} className={LABEL}>Job description</label>
            <textarea id={ids.text} required minLength={20} className={cn(AREA, "mt-1 min-h-[12rem]")} value={text} onChange={(e) => setText(e.target.value)} />
          </div>
          <Button type="submit" loading={busy === "analyse"}>
            Analyse
          </Button>
        </form>
        <Failure error={error} />
      </Panel>
      {res && (
        <Panel>
          <h2 className="font-display text-lg text-ink">What it says</h2>
          <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3">
            <Field label="Stipend"><Value>{stipendText(res.stipend)}</Value></Field>
            <Field label="Work mode"><Value>{workModeText(res.work_mode)}</Value></Field>
            <Field label="Duration"><Value>{given(res.duration)}</Value></Field>
            <Field label="Deadline"><Value>{deadlineText(res.deadline)}</Value></Field>
            <Field label="Experience asked"><Value>{res.years_required ? `${res.years_required}+ years` : NOT_GIVEN}</Value></Field>
            <Field label="Degrees named"><Value>{res.degrees.length ? res.degrees.join(", ") : NOT_GIVEN}</Value></Field>
            <Field label="Skills"><Value>{res.skills.length ? res.skills.join(", ") : NOT_GIVEN}</Value></Field>
            <Field label="Eligibility"><Value>{res.eligibility.length ? res.eligibility.join(" ") : NOT_GIVEN}</Value></Field>
            <Field label="Internship">{res.is_internship ? "Yes" : "No"}</Field>
          </dl>
          <MatchBlock m={res.match} />
        </Panel>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ page

export function CareerView() {
  const [tab, setTab] = useState<Tab>("opportunities");
  const [reloadKey, setReloadKey] = useState(0);
  const [erasing, setErasing] = useState(false);
  const { busy, error, run } = useAction();
  const changed = useCallback(() => setReloadKey((n) => n + 1), []);
  return (
    <div className="space-y-5">
      <PageHeader
        title="Career"
        description="Internships and jobs from company job boards, ranked for you with paid internships first. Resumes and letters use only your own facts. JARVIS never applies or contacts anyone for you."
        actions={
          <Button variant="ghost" onClick={() => setErasing(true)}>
            <Trash2 className="size-4" aria-hidden /> Erase career data
          </Button>
        }
      />
      <OverviewStrip reloadKey={reloadKey} />
      <Segmented label="Career sections" value={tab} onChange={setTab} options={TABS} />
      {tab === "opportunities" && <OpportunitiesTab reloadKey={reloadKey} onChange={changed} />}
      {tab === "applications" && <ApplicationsTab reloadKey={reloadKey} onChange={changed} />}
      {tab === "profile" && <ProfileTab onChange={changed} />}
      {tab === "boards" && <BoardsTab onChange={changed} />}
      {tab === "analyse" && <AnalyseTab />}
      <Failure error={error} />
      {erasing && (
        <ConfirmDialog
          title="Erase all career data?"
          confirmLabel="Erase"
          busy={busy === "erase"}
          onCancel={() => setErasing(false)}
          onConfirm={() =>
            void run("erase", async () => {
              await career.erase();
              setErasing(false);
              changed();
            })
          }
        >
          Your profile, followed boards, saved roles, applications and documents are deleted from JARVIS. This cannot be undone.
          Nothing is changed at LinkedIn or any company.
        </ConfirmDialog>
      )}
    </div>
  );
}
