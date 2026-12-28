"use client";

import { useCallback, useRef, useState } from "react";
import { BookOpenText, Download, FileSearch, FileText, Link2, Plus, Quote, Search, Trash2, Upload } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, EmptyState, PageHeader, Panel, Segmented, Skeleton, TextField } from "@/components/ui";
import { ApiError } from "@/lib/api";
import {
  authorLine,
  authorship,
  checkSummary,
  ERASE_PHRASE,
  fileProblem,
  FORMAT_LABEL,
  KIND_OPTIONS,
  PROVIDER_LABEL,
  READABLE,
  research,
  type Analysis,
  type CiteStyle,
  type Comparison,
  type ExportFormat,
  type Gaps,
  type ProjectDetail,
  type Report,
  type ReportKind,
  type SearchResponse,
  type Source,
} from "@/lib/research";
import { useAsync } from "@/lib/use-async";

const AREA =
  "w-full rounded-[var(--radius-md)] border border-border bg-bg-elevated px-3.5 py-2.5 text-[15px] text-ink placeholder:text-muted focus-visible:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-soft";
const SELECT = AREA.replace("py-2.5", "h-10 py-0");
const FORMATS: ExportFormat[] = ["md", "docx", "pdf", "xlsx", "pptx", "html"];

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

function save(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function ErrorLine({ error }: { error: ApiError | null }) {
  return error ? (
    <div className="mt-3">
      <Alert requestId={error.requestId}>{error.message}</Alert>
    </div>
  ) : null;
}

/** Plain-text rendering of Markdown: no HTML from sources or models ever reaches the page. */
function Body({ text }: { text: string }) {
  return <div className="max-h-[60vh] overflow-auto whitespace-pre-wrap break-words text-sm leading-relaxed text-ink">{text}</div>;
}

function SourceMeta({ s }: { s: Pick<Source, "authors" | "year" | "venue" | "provider" | "cited_by" | "open_access" | "doi"> }) {
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[13px] text-muted">
      <span>{authorLine(s.authors)}</span>
      <span>· {s.year ?? "year not given"}</span>
      {s.venue && <span>· {s.venue}</span>}
      <Badge>{PROVIDER_LABEL[s.provider] ?? s.provider}</Badge>
      {s.open_access === true && <Badge tone="success">Open access</Badge>}
      {s.cited_by !== null && s.cited_by !== undefined && <Badge>Cited by {s.cited_by}</Badge>}
      {s.doi && <span className="font-mono text-[12px]">doi:{s.doi}</span>}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ search

function SearchPanel({ projects, onAdded }: { projects: { id: string; title: string }[]; onAdded: () => void }) {
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<"papers" | "web">("papers");
  const [res, setRes] = useState<SearchResponse | null>(null);
  const [target, setTarget] = useState(projects[0]?.id ?? "");
  const [added, setAdded] = useState<Record<string, boolean>>({});
  const act = useAction();

  return (
    <Panel>
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          void act.run("search", async () => setRes(await research.search(q, kind)));
        }}
      >
        <div className="min-w-64 flex-1">
          <TextField label="Search terms" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. rainwater harvesting groundwater" minLength={2} required />
        </div>
        <Segmented
          label="What to search"
          value={kind}
          onChange={setKind}
          options={[
            { value: "papers", label: "Papers" },
            { value: "web", label: "Web" },
          ]}
        />
        <Button type="submit" loading={act.busy === "search"}>
          <Search className="size-4" aria-hidden /> Search
        </Button>
      </form>
      <p className="mt-2 text-[13px] text-muted">
        Papers come from OpenAlex and arXiv (arXiv papers are preprints, not peer reviewed). Every result shows which
        service returned it. Text from sources is treated as data, never as instructions.
      </p>
      <ErrorLine error={act.error} />
      {res && (
        <div className="mt-5">
          {res.notes.map((n) => (
            <p key={n} role="status" className="mb-2 rounded-[var(--radius-md)] border border-warning/40 bg-warning/10 px-3 py-2 text-[13px] text-ink">
              {n}
            </p>
          ))}
          {Object.entries(res.errors).map(([k, v]) => (
            <p key={k} className="mb-2 text-[13px] text-danger">
              {PROVIDER_LABEL[k] ?? k}: {v}
            </p>
          ))}
          {projects.length > 0 && (
            <label className="mb-3 flex items-center gap-2 text-[13px] text-ink-2">
              Add to
              <select className={`${SELECT} max-w-xs`} value={target} onChange={(e) => setTarget(e.target.value)} aria-label="Project to add results to">
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title}
                  </option>
                ))}
              </select>
            </label>
          )}
          {res.results.length === 0 ? (
            <p className="text-sm text-ink-2">Nothing found. Try other words.</p>
          ) : (
            <ul className="divide-y divide-border">
              {res.results.map((r) => (
                <li key={r.ref} className="py-3">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-ink">{r.title}</p>
                      <SourceMeta s={r} />
                      {r.abstract && <p className="mt-1.5 line-clamp-3 text-[13px] text-ink-2">{r.abstract}</p>}
                      {r.url && (
                        <a className="mt-1 inline-flex items-center gap-1 text-[13px] text-accent hover:underline" href={r.url} target="_blank" rel="noreferrer noopener">
                          <Link2 className="size-3.5" aria-hidden /> Open at the source
                        </a>
                      )}
                    </div>
                    {target && (
                      <Button
                        variant="outline"
                        disabled={added[r.ref]}
                        loading={act.busy === r.ref}
                        onClick={() =>
                          void act.run(r.ref, async () => {
                            await research.addSource(target, { ref: r.ref });
                            setAdded((a) => ({ ...a, [r.ref]: true }));
                            onAdded();
                          })
                        }
                      >
                        {added[r.ref] ? "Added" : "Add source"}
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ project

function AddSource({ projectId, onDone }: { projectId: string; onDone: () => void }) {
  const [value, setValue] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const act = useAction();
  const add = () => {
    const v = value.trim();
    const body = /^https?:\/\//i.test(v) && !/doi\.org\//i.test(v) ? { url: v } : { doi: v };
    void act.run("add", async () => {
      await research.addSource(projectId, body);
      setValue("");
      onDone();
    });
  };
  return (
    <div className="mt-4 rounded-[var(--radius-md)] border border-border p-4">
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          add();
        }}
      >
        <div className="min-w-64 flex-1">
          <TextField
            label="Add by DOI or link"
            hint="A DOI is looked up at Crossref; a link is read once (robots.txt is respected; private addresses are refused)."
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder="10.1234/abcd or https://…"
            required
          />
        </div>
        <Button type="submit" variant="outline" loading={act.busy === "add"}>
          <Plus className="size-4" aria-hidden /> Add
        </Button>
        <Button type="button" variant="outline" loading={act.busy === "file"} onClick={() => fileRef.current?.click()}>
          <Upload className="size-4" aria-hidden /> Add a file
        </Button>
        <input
          ref={fileRef}
          type="file"
          className="sr-only"
          accept={READABLE}
          aria-label="Choose a file to add as a source"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (!f) return;
            const problem = fileProblem(f);
            setFileError(problem);
            if (!problem)
              void act.run("file", async () => {
                await research.addFile(projectId, f);
                onDone();
              });
          }}
        />
      </form>
      {fileError && <p className="mt-2 text-[13px] text-danger">{fileError}</p>}
      <p className="mt-2 text-[13px] text-muted">Files: PDF, DOCX, XLSX, PPTX, Markdown, text or HTML, up to 20 MB. Only the text is kept.</p>
      <ErrorLine error={act.error} />
    </div>
  );
}

function SourceRow({ s, onChange }: { s: Source; onChange: () => void }) {
  const act = useAction();
  const v = s.verification;
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <p className="font-medium text-ink">
            <span className="mr-1.5 font-mono text-[13px] text-muted">[{s.n}]</span>
            {s.title}
          </p>
          <SourceMeta s={s} />
          <p className="mt-1 text-[12px]">
            {v?.verified ? (
              <span className="text-success">✓ {v.how}</span>
            ) : (
              <span className="text-warning">Unverified: {v?.how ?? "added by hand"}</span>
            )}
            {s.has_full_text ? <span className="text-muted"> · full text stored ({s.full_text_chars.toLocaleString("en-IN")} characters)</span> : <span className="text-muted"> · abstract only</span>}
          </p>
        </div>
        <div className="flex gap-2">
          {!s.has_full_text && (s.pdf_url || s.url) && (
            <Button variant="outline" loading={act.busy === "fetch"} onClick={() => void act.run("fetch", async () => { await research.fetchSource(s.id); onChange(); })}>
              Read full text
            </Button>
          )}
          <Button
            variant="ghost"
            aria-label={`Remove source ${s.n}`}
            loading={act.busy === "rm"}
            onClick={() => void act.run("rm", async () => { await research.removeSource(s.id); onChange(); })}
          >
            <Trash2 className="size-4" aria-hidden />
          </Button>
        </div>
      </div>
      <ErrorLine error={act.error} />
    </li>
  );
}

function Findings({ p, onChange }: { p: ProjectDetail; onChange: () => void }) {
  const [sourceId, setSourceId] = useState(p.source_list[0]?.id ?? "");
  const [quote, setQuote] = useState("");
  const [note, setNote] = useState("");
  const act = useAction();
  return (
    <div>
      <h3 className="text-base font-semibold text-ink">Verified findings</h3>
      <p className="mt-0.5 text-[13px] text-muted">A finding is saved only if its quote appears word for word in the source.</p>
      {p.finding_list.length > 0 && (
        <ul className="mt-3 space-y-2">
          {p.finding_list.map((f) => (
            <li key={f.id} className="rounded-[var(--radius-md)] border border-border px-3 py-2">
              <p className="text-sm text-ink">
                <Quote className="mr-1 inline size-3.5 text-muted" aria-hidden />“{f.quote}”
              </p>
              <p className="mt-1 text-[12px] text-muted">
                Source [{f.source_n}] · {f.location} · <span className="text-success">verified</span>
                {f.note && <> · your note: {f.note}</>}
              </p>
            </li>
          ))}
        </ul>
      )}
      {p.source_list.length > 0 && (
        <form
          className="mt-3 grid gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void act.run("finding", async () => {
              await research.addFinding(sourceId, quote, note);
              setQuote("");
              setNote("");
              onChange();
            });
          }}
        >
          <label className="text-[13px] font-medium text-ink-2">
            Source
            <select className={`${SELECT} mt-1`} value={sourceId} onChange={(e) => setSourceId(e.target.value)}>
              {p.source_list.map((s) => (
                <option key={s.id} value={s.id}>
                  [{s.n}] {s.title.slice(0, 90)}
                </option>
              ))}
            </select>
          </label>
          <label className="text-[13px] font-medium text-ink-2">
            Exact quote
            <textarea className={`${AREA} mt-1`} rows={2} value={quote} onChange={(e) => setQuote(e.target.value)} minLength={8} required />
          </label>
          <TextField label="Your note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
          <div>
            <Button type="submit" variant="outline" loading={act.busy === "finding"}>
              Save finding
            </Button>
          </div>
        </form>
      )}
      <ErrorLine error={act.error} />
    </div>
  );
}

function Analyse({ p, onReport }: { p: ProjectDetail; onReport: (r: Report) => void }) {
  const [cmp, setCmp] = useState<Comparison | null>(null);
  const [gaps, setGaps] = useState<Gaps | null>(null);
  const [bib, setBib] = useState<{ style: CiteStyle; text: string } | null>(null);
  const [style, setStyle] = useState<CiteStyle>("apa");
  const [kind, setKind] = useState<ReportKind>("literature_review");
  const act = useAction();
  const none = p.source_list.length === 0;
  return (
    <div>
      <h3 className="text-base font-semibold text-ink">Analyse</h3>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="outline" disabled={none} loading={act.busy === "cmp"} onClick={() => void act.run("cmp", async () => setCmp(await research.compare(p.id)))}>
          Compare sources
        </Button>
        <Button variant="outline" disabled={none} loading={act.busy === "gaps"} onClick={() => void act.run("gaps", async () => setGaps(await research.gaps(p.id)))}>
          Find gaps
        </Button>
        <Segmented
          label="Citation style"
          value={style}
          onChange={(s) => {
            setStyle(s);
            if (bib) void act.run("bib", async () => setBib(await research.bibliography(p.id, s)));
          }}
          options={[
            { value: "apa", label: "APA" },
            { value: "ieee", label: "IEEE" },
            { value: "bibtex", label: "BibTeX" },
          ]}
        />
        <Button variant="outline" disabled={none} loading={act.busy === "bib"} onClick={() => void act.run("bib", async () => setBib(await research.bibliography(p.id, style)))}>
          Bibliography
        </Button>
      </div>
      <ErrorLine error={act.error} />
      {cmp && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <caption className="mb-2 text-left text-muted">{cmp.note}</caption>
            <thead className="text-muted">
              <tr>
                {["#", "Source", "Year", "Service", "Cited by", "Open access", "Full text", "Findings", "Key terms"].map((h) => (
                  <th key={h} scope="col" className="border-b border-border px-2 py-1.5 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {cmp.rows.map((r) => (
                <tr key={r.id} className="border-b border-border align-top">
                  <td className="px-2 py-1.5 font-mono">{r.n}</td>
                  <td className="px-2 py-1.5 text-ink">{r.title}</td>
                  <td className="px-2 py-1.5">{r.year ?? "not given"}</td>
                  <td className="px-2 py-1.5">{PROVIDER_LABEL[r.provider] ?? r.provider}{r.provider === "arxiv" ? " (preprint)" : ""}</td>
                  <td className="px-2 py-1.5">{r.cited_by ?? "not given"}</td>
                  <td className="px-2 py-1.5">{r.open_access === null ? "not given" : r.open_access ? "yes" : "no"}</td>
                  <td className="px-2 py-1.5">{r.full_text ? "yes" : "no"}</td>
                  <td className="px-2 py-1.5">{r.findings}</td>
                  <td className="px-2 py-1.5 text-muted">{r.key_terms.join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {cmp.terms_in_several_sources.length > 0 && (
            <p className="mt-2 text-[13px] text-ink-2">In several sources: {cmp.terms_in_several_sources.join(", ")}</p>
          )}
        </div>
      )}
      {gaps && (
        <div className="mt-4 space-y-2">
          <p className="text-[13px] text-muted">{gaps.note}</p>
          {gaps.stated_by_sources.map((g) => (
            <p key={g.quote} className="rounded-[var(--radius-md)] border border-border px-3 py-2 text-sm text-ink">
              “{g.quote}” <span className="text-[12px] text-muted">[{g.source_n}], {g.location}</span>
            </p>
          ))}
          {gaps.observations.map((o) => (
            <p key={o} className="text-[13px] text-ink-2">• {o}</p>
          ))}
          {gaps.stated_by_sources.length === 0 && gaps.observations.length === 0 && <p className="text-sm text-ink-2">No gaps stated by the sources.</p>}
        </div>
      )}
      {bib && (
        <div className="mt-4">
          <pre className="max-h-72 overflow-auto whitespace-pre-wrap rounded-[var(--radius-md)] border border-border bg-bg-elevated p-3 font-mono text-[12px] text-ink">{bib.text || "No sources yet."}</pre>
          <Button variant="ghost" className="mt-1" onClick={() => void navigator.clipboard?.writeText(bib.text)}>
            Copy
          </Button>
        </div>
      )}
      <div className="mt-5 flex flex-wrap items-end gap-3 border-t border-border pt-4">
        <label className="text-[13px] font-medium text-ink-2">
          Write a
          <select className={`${SELECT} mt-1 w-56`} value={kind} onChange={(e) => setKind(e.target.value as ReportKind)}>
            {KIND_OPTIONS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
        </label>
        <Button disabled={none} loading={act.busy === "gen"} onClick={() => void act.run("gen", async () => onReport(await research.generate(p.id, kind)))}>
          <FileText className="size-4" aria-hidden /> Generate
        </Button>
        <p className="w-full text-[13px] text-muted">
          With a model available, the text is an AI interpretation and is labelled as one; citations are checked and
          any to a missing source are removed. Without a model, JARVIS writes an extract of quotes and facts only.
        </p>
      </div>
    </div>
  );
}

function ProjectPane({ id, onChanged, onReport }: { id: string; onChanged: () => void; onReport: (r: Report) => void }) {
  const p = useAsync(() => research.project(id), [id]);
  const [confirm, setConfirm] = useState(false);
  const act = useAction();
  if (p.status === "loading") return <Skeleton className="h-96" />;
  if (p.status === "error") return <Alert requestId={p.error.requestId}>{p.error.message}</Alert>;
  const d = p.data;
  const refresh = () => {
    void p.reload();
    onChanged();
  };
  return (
    <Panel>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-ink">{d.title}</h2>
          {d.question && <p className="mt-1 text-sm text-ink-2">{d.question}</p>}
        </div>
        <Button variant="danger" onClick={() => setConfirm(true)}>
          Delete project
        </Button>
      </div>
      <h3 className="mt-6 text-base font-semibold text-ink">Sources ({d.source_list.length})</h3>
      {d.source_list.length === 0 ? (
        <p className="mt-2 text-sm text-ink-2">No sources yet. Search for papers, or add one by DOI, link or file.</p>
      ) : (
        <ul className="mt-1 divide-y divide-border">
          {d.source_list.map((s) => (
            <SourceRow key={s.id} s={s} onChange={refresh} />
          ))}
        </ul>
      )}
      <AddSource projectId={d.id} onDone={refresh} />
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Findings p={d} onChange={refresh} />
        <Analyse
          p={d}
          onReport={(r) => {
            refresh();
            onReport(r);
          }}
        />
      </div>
      {d.report_list.length > 0 && (
        <div className="mt-6">
          <h3 className="text-base font-semibold text-ink">Reports</h3>
          <ul className="mt-2 space-y-1">
            {d.report_list.map((r) => {
              const a = authorship(r);
              return (
                <li key={r.id}>
                  <button type="button" className="flex w-full flex-wrap items-center gap-2 rounded px-1 py-1.5 text-left text-sm hover:bg-surface-hover" onClick={() => onReport(r)}>
                    <span className="text-ink">{r.title}</span>
                    <Badge tone={a.tone}>{a.label}</Badge>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}
      {confirm && (
        <ConfirmDialog
          title="Delete this project?"
          confirmLabel="Delete project"
          busy={act.busy === "del"}
          onCancel={() => setConfirm(false)}
          onConfirm={() =>
            void act.run("del", async () => {
              await research.deleteProject(d.id);
              setConfirm(false);
              onChanged();
            })
          }
        >
          Its sources and findings are deleted. Its reports stay in Documents.
        </ConfirmDialog>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------ documents

function ReportPane({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const r = useAsync(() => research.report(id), [id]);
  const [editing, setEditing] = useState<{ title: string; body: string } | null>(null);
  const act = useAction();
  if (r.status === "loading") return <Skeleton className="h-72" />;
  if (r.status === "error") return <Alert requestId={r.error.requestId}>{r.error.message}</Alert>;
  const rep = r.data;
  const a = authorship(rep);
  const checks = checkSummary(rep.checks);
  return (
    <Panel>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-ink">{rep.title}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <Badge>{rep.kind_label}</Badge>
            <Badge tone={a.tone}>{a.label}</Badge>
          </div>
          <p className="mt-1 text-[13px] text-muted">{a.hint}</p>
          {checks && <p className="mt-1 text-[13px] text-ink-2">Citation check: {checks}</p>}
        </div>
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>
      <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label="Export">
        {FORMATS.map((f) => (
          <Button
            key={f}
            variant="outline"
            loading={act.busy === f}
            onClick={() =>
              void act.run(f, async () => {
                const { blob, filename } = await research.export(rep.id, f);
                save(blob, filename);
              })
            }
          >
            <Download className="size-4" aria-hidden /> {FORMAT_LABEL[f]}
          </Button>
        ))}
      </div>
      <ErrorLine error={act.error} />
      <div className="mt-4 rounded-[var(--radius-md)] border border-border p-4">
        {editing ? (
          <form
            className="grid gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              void act.run("save", async () => {
                await research.updateDocument(rep.id, editing.title, editing.body);
                setEditing(null);
                void r.reload();
                onChanged();
              });
            }}
          >
            <TextField label="Title" value={editing.title} onChange={(e) => setEditing({ ...editing, title: e.target.value })} required />
            <label className="text-[13px] font-medium text-ink-2">
              Text (Markdown)
              <textarea className={`${AREA} mt-1 font-mono text-[13px]`} rows={18} value={editing.body} onChange={(e) => setEditing({ ...editing, body: e.target.value })} />
            </label>
            <div className="flex gap-2">
              <Button type="submit" loading={act.busy === "save"}>
                Save
              </Button>
              <Button type="button" variant="ghost" onClick={() => setEditing(null)}>
                Cancel
              </Button>
            </div>
          </form>
        ) : (
          <>
            <Body text={rep.body ?? ""} />
            <div className="mt-3 flex gap-2">
              <Button variant="outline" onClick={() => setEditing({ title: rep.title, body: rep.body ?? "" })}>
                Edit
              </Button>
              <Button
                variant="danger"
                loading={act.busy === "rm"}
                onClick={() =>
                  void act.run("rm", async () => {
                    await research.removeReport(rep.id);
                    onChanged();
                    onClose();
                  })
                }
              >
                Delete
              </Button>
            </div>
          </>
        )}
      </div>
    </Panel>
  );
}

function Documents({ open, onOpen }: { open: string | null; onOpen: (id: string | null) => void }) {
  const list = useAsync(() => research.reports(), []);
  const [draft, setDraft] = useState<{ title: string; body: string } | null>(null);
  const act = useAction();
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,320px)_1fr]">
      <Panel>
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-ink">Documents and reports</h2>
          <Button variant="outline" onClick={() => setDraft({ title: "", body: "" })}>
            <Plus className="size-4" aria-hidden /> New
          </Button>
        </div>
        {list.status === "loading" ? (
          <Skeleton className="mt-4 h-40" />
        ) : list.status === "error" ? (
          <Alert requestId={list.error.requestId}>{list.error.message}</Alert>
        ) : list.data.length === 0 ? (
          <p className="mt-3 text-sm text-ink-2">Nothing yet. Write a document, or generate a report from a project.</p>
        ) : (
          <ul className="mt-3 space-y-1">
            {list.data.map((r) => (
              <li key={r.id}>
                <button
                  type="button"
                  aria-current={open === r.id || undefined}
                  onClick={() => onOpen(r.id)}
                  className={`w-full rounded px-2 py-2 text-left hover:bg-surface-hover ${open === r.id ? "bg-surface-hover" : ""}`}
                >
                  <span className="block text-sm text-ink">{r.title}</span>
                  <span className="text-[12px] text-muted">
                    {r.kind_label} · {authorship(r).label}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      {draft ? (
        <Panel>
          <h2 className="text-lg font-semibold text-ink">New document</h2>
          <form
            className="mt-3 grid gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              void act.run("new", async () => {
                const r = await research.saveDocument(draft.title, draft.body);
                setDraft(null);
                void list.reload();
                onOpen(r.id);
              });
            }}
          >
            <TextField label="Title" value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} required />
            <label className="text-[13px] font-medium text-ink-2">
              Text (Markdown: # headings, - lists, | tables |)
              <textarea className={`${AREA} mt-1 font-mono text-[13px]`} rows={16} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
            </label>
            <div className="flex gap-2">
              <Button type="submit" loading={act.busy === "new"}>
                Save
              </Button>
              <Button type="button" variant="ghost" onClick={() => setDraft(null)}>
                Cancel
              </Button>
            </div>
          </form>
          <ErrorLine error={act.error} />
        </Panel>
      ) : open ? (
        <ReportPane id={open} onClose={() => onOpen(null)} onChanged={() => void list.reload()} />
      ) : (
        <EmptyState icon={<FileText className="size-6" />} title="Open a document">
          Export any document as Markdown, Word, PDF, Excel, PowerPoint or HTML.
        </EmptyState>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ analyse a file

function FileAnalysis() {
  const [res, setRes] = useState<Analysis | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const act = useAction();
  return (
    <Panel>
      <h2 className="text-lg font-semibold text-ink">Analyse a file</h2>
      <p className="mt-1 text-sm text-ink-2">
        Counts, sections and references in a PDF, DOCX, XLSX, PPTX, Markdown, text or HTML file. The file is read and
        not kept.
      </p>
      <label className="mt-4 inline-flex cursor-pointer items-center gap-2 rounded-[var(--radius-md)] border border-border-strong px-4 py-2 text-sm text-ink hover:bg-surface-hover">
        <FileSearch className="size-4" aria-hidden /> Choose a file
        <input
          type="file"
          className="sr-only"
          accept={READABLE}
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (!f) return;
            const p = fileProblem(f);
            setProblem(p);
            if (!p) void act.run("analyse", async () => setRes(await research.analyze(f)));
          }}
        />
      </label>
      {act.busy && <p className="mt-2 text-[13px] text-muted">Reading…</p>}
      {problem && <p className="mt-2 text-[13px] text-danger">{problem}</p>}
      <ErrorLine error={act.error} />
      {res && (
        <div className="mt-4 space-y-2 text-sm">
          <p className="text-ink">
            <Badge>{res.kind.toUpperCase()}</Badge> {res.title ?? "No title in the file"}
          </p>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-1 sm:grid-cols-5">
            {[
              ["Pages", res.stats.pages],
              ["Words", res.stats.words],
              ["Reading time (min)", res.stats.reading_minutes],
              ["References found", res.stats.references_found],
              ["DOI in text", res.doi_in_text],
            ].map(([k, v]) => (
              <div key={String(k)}>
                <dt className="text-[12px] text-muted">{k}</dt>
                <dd className="text-ink tabular-nums">{v === null || v === undefined ? "not found" : String(typeof v === "number" ? v.toLocaleString("en-IN") : v)}</dd>
              </div>
            ))}
          </dl>
          {res.stats.sections_found.length > 0 && <p className="text-ink-2">Sections: {res.stats.sections_found.join(", ")}</p>}
          {res.stats.frequent_terms.length > 0 && (
            <p className="text-ink-2">Frequent terms: {res.stats.frequent_terms.map((t) => `${t.term} (${t.count})`).join(", ")}</p>
          )}
          {res.notes.map((n) => (
            <p key={n} className="text-warning">
              {n}
            </p>
          ))}
          <Body text={res.preview} />
        </div>
      )}
    </Panel>
  );
}

// ------------------------------------------------------------------------------------------- view

type Tab = "projects" | "search" | "documents" | "file";

export function ResearchView() {
  const overview = useAsync(() => research.overview(), []);
  const projects = useAsync(() => research.projects(), []);
  const [tab, setTab] = useState<Tab>("projects");
  const [selected, setSelected] = useState<string | null>(null);
  const [openReport, setOpenReport] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [question, setQuestion] = useState("");
  const [erase, setErase] = useState(false);
  const [phrase, setPhrase] = useState("");
  const act = useAction();

  const list = projects.status === "ready" ? projects.data : [];
  const current = selected ?? list[0]?.id ?? null;

  return (
    <div>
      <PageHeader
        title="Research"
        description="Find papers and web sources, keep verified quotes, compare sources and write cited reports. Every source shows where it came from."
        actions={
          <Segmented
            label="Section"
            value={tab}
            onChange={setTab}
            options={[
              { value: "projects", label: "Projects" },
              { value: "search", label: "Search" },
              { value: "documents", label: "Documents" },
              { value: "file", label: "Analyse a file" },
            ]}
          />
        }
      />
      {overview.status === "ready" && overview.data.web_search === "wikipedia" && tab === "search" && (
        <p role="status" className="mb-4 rounded-[var(--radius-md)] border border-border px-3.5 py-2.5 text-[13px] text-ink-2">
          Web search uses Wikipedia until you add your own Brave Search key as <code className="font-mono">JARVIS_BRAVE_API_KEY</code> in .env;
          Wikipedia also needs <code className="font-mono">JARVIS_CONTACT</code> (it refuses tools that do not say who they are). Paper search needs no key.
        </p>
      )}
      {tab === "search" && <SearchPanel projects={list} onAdded={() => void projects.reload()} />}
      {tab === "documents" && <Documents open={openReport} onOpen={setOpenReport} />}
      {tab === "file" && <FileAnalysis />}
      {tab === "projects" && (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,300px)_1fr]">
          <div className="space-y-4">
            <Panel>
              <h2 className="text-base font-semibold text-ink">New project</h2>
              <form
                className="mt-3 grid gap-3"
                onSubmit={(e) => {
                  e.preventDefault();
                  void act.run("create", async () => {
                    const p = await research.createProject(title, question);
                    setTitle("");
                    setQuestion("");
                    await projects.reload();
                    setSelected(p.id);
                  });
                }}
              >
                <TextField label="Title" value={title} onChange={(e) => setTitle(e.target.value)} required />
                <label className="text-[13px] font-medium text-ink-2">
                  Research question
                  <textarea className={`${AREA} mt-1`} rows={3} value={question} onChange={(e) => setQuestion(e.target.value)} />
                </label>
                <Button type="submit" loading={act.busy === "create"}>
                  <Plus className="size-4" aria-hidden /> Create
                </Button>
              </form>
              <ErrorLine error={act.error} />
            </Panel>
            {projects.status === "loading" ? (
              <Skeleton className="h-40" />
            ) : projects.status === "error" ? (
              <Alert requestId={projects.error.requestId}>{projects.error.message}</Alert>
            ) : (
              list.length > 0 && (
                <Panel>
                  <h2 className="text-base font-semibold text-ink">Projects</h2>
                  <ul className="mt-2 space-y-1">
                    {list.map((p) => (
                      <li key={p.id}>
                        <button
                          type="button"
                          aria-current={current === p.id || undefined}
                          onClick={() => setSelected(p.id)}
                          className={`w-full rounded px-2 py-2 text-left hover:bg-surface-hover ${current === p.id ? "bg-surface-hover" : ""}`}
                        >
                          <span className="block text-sm text-ink">{p.title}</span>
                          <span className="text-[12px] text-muted">
                            {p.sources ?? 0} sources · {p.findings ?? 0} findings · {p.reports ?? 0} reports
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </Panel>
              )
            )}
            <Button variant="ghost" className="text-danger" onClick={() => setErase(true)}>
              Erase all research data
            </Button>
          </div>
          {current ? (
            <ProjectPane
              key={current}
              id={current}
              onChanged={() => {
                void projects.reload().then((l) => {
                  if (l && !l.some((p) => p.id === current)) setSelected(null);
                });
              }}
              onReport={(r) => {
                setOpenReport(r.id);
                setTab("documents");
              }}
            />
          ) : (
            <EmptyState icon={<BookOpenText className="size-6" />} title="Start a research project">
              A project keeps your question, sources, verified quotes and reports together.
            </EmptyState>
          )}
        </div>
      )}
      {erase && (
        <ConfirmDialog
          title="Erase all research data?"
          confirmLabel="Erase"
          busy={act.busy === "erase"}
          confirmDisabled={phrase !== ERASE_PHRASE}
          onCancel={() => {
            setErase(false);
            setPhrase("");
          }}
          onConfirm={() =>
            void act.run("erase", async () => {
              await research.erase();
              setErase(false);
              setPhrase("");
              setSelected(null);
              void projects.reload();
            })
          }
        >
          <p>Every project, source, finding, report and document is deleted. This cannot be undone.</p>
          <div className="mt-3">
            <TextField label={`Type ${ERASE_PHRASE} to confirm`} value={phrase} onChange={(e) => setPhrase(e.target.value)} />
          </div>
        </ConfirmDialog>
      )}
    </div>
  );
}
