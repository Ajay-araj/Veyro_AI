import { useState } from "react";
import { Check, ChevronDown, ChevronRight, Copy, Loader2, Mail } from "lucide-react";
import { draftApplication, extractApiError, getResumeFile, recordApplication } from "../api/veyroApi";
import { authEnabled, connectGmail, getGmailToken } from "../auth/supabase";
import {
  GmailNotConnected,
  createGmailDraft,
  downloadBlob,
  findEmail,
  gmailComposeUrl,
} from "../mail/gmail";
import Markdown from "./Markdown";

const ICON = { size: 16, strokeWidth: 1.5 };
const isDemoJob = (job) => job?.source_name === "demo";

const BTN_PRIMARY =
  "inline-flex items-center gap-1.5 rounded-control border border-primary bg-primary px-3 py-1.5 text-small font-medium text-white transition-colors duration-150 hover:bg-primary-hover disabled:opacity-50";
const BTN_SECONDARY =
  "inline-flex items-center gap-1.5 rounded-control border border-hairline bg-surface px-3 py-1.5 text-small font-medium transition-colors duration-150 hover:bg-surface-subtle disabled:opacity-50";
const BTN_TEXT =
  "inline-flex items-center gap-1.5 rounded-control px-2 py-1.5 text-small font-medium text-ink-secondary transition-colors duration-150 hover:text-ink";

/** Amber dot: demo data. Green dot: a real job fetched live from a job site. */
export function SourceDot({ demo, className = "" }) {
  return (
    <span
      className={`inline-block h-1.5 w-1.5 shrink-0 rounded-full ${demo ? "bg-waiting" : "bg-accepted"} ${className}`}
      title={demo ? "Demo data" : "Real job, fetched live"}
      aria-label={demo ? "Demo data" : "Real job"}
    />
  );
}

/** "Internship" or "Job" tag, so the two are never mixed up. */
function TypeBadge({ type }) {
  const intern = type === "internship";
  return (
    <span
      className={`shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium uppercase tracking-wide ${
        intern ? "border border-interview/30 bg-interview-surface text-on-interview" : "border border-hairline bg-paper text-ink"
      }`}
    >
      {intern ? "Internship" : "Job"}
    </span>
  );
}

function formatSalary(job) {
  const low = job.salary_min;
  const high = job.salary_max;
  if (!low && !high) return "";
  const currency = job.salary_currency === "INR" ? "₹" : job.salary_currency ? `${job.salary_currency} ` : "";
  // Shown per month, which is how most people in India think about pay.
  const fmt = (n) => Math.round(Number(n) / 12).toLocaleString("en-IN");
  if (low && high && low !== high) return `${currency}${fmt(low)}–${fmt(high)} / month`;
  return `${currency}${fmt(low || high)} / month`;
}

function formatPosted(text) {
  if (!text) return "";
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return "";
  return `posted ${date.toLocaleDateString("en-IN", { day: "numeric", month: "short" })}`;
}

// Jobspipe names sites in lower case ("linkedin"); show them properly.
const SITE_NAMES = { linkedin: "LinkedIn", indeed: "Indeed", jsearch: "JSearch", jobspipe: "Jobspipe", demo: "Demo" };

function sourceLabel(name) {
  if (!name) return "";
  // Feeds tag listings "jsearch:LinkedIn"; show the original site.
  const [feed, publisher] = name.split(":");
  const site = publisher || feed;
  return SITE_NAMES[site.toLowerCase()] || site.charAt(0).toUpperCase() + site.slice(1);
}

function scoreStyle(score) {
  if (score >= 4) return "bg-accepted-surface text-on-accepted";
  if (score >= 3) return "bg-waiting-surface text-on-waiting";
  return "bg-paper text-ink-secondary";
}

const REASON_LABELS = { role: "Role", skills: "Skills", experience: "Experience", salary: "Salary" };

/** A job: where it is, what it pays, its score out of 5 and why, and the apply kit. */
export function JobCard({ rec, resumeId, compact = false }) {
  const [kitOpen, setKitOpen] = useState(false);
  const [saved, setSaved] = useState("");
  const job = rec.job;
  const demo = isDemoJob(job);
  const score = rec.fit_score ?? (demo ? null : 1 + (4 * (rec.match_score || 0)) / 100);
  const salary = formatSalary(job);
  const reasons = Object.entries(rec.fit_reasons || {});
  const summary = rec.fit_summary || rec.recommendation_reason;

  async function saveForLater() {
    try {
      await recordApplication({ job_id: job.id, status: "saved" });
      setSaved("Saved. It's in Applications.");
    } catch (err) {
      setSaved(extractApiError(err, "Couldn't save it."));
    }
  }

  return (
    <article className="flex flex-col gap-3 rounded-card border border-hairline bg-surface p-4">
      <header className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2">
            <SourceDot demo={demo} />
            <h3 className="text-title font-semibold">{job.title}</h3>
            <TypeBadge type={job.employment_type} />
          </div>
          <p className="font-mono text-label text-ink">
            {[job.company, job.location, salary].filter(Boolean).join(" · ")}
          </p>
          <p className="text-small text-ink-secondary">
            {[sourceLabel(job.source_name) && `via ${sourceLabel(job.source_name)}`, formatPosted(job.posted_date)]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        {score !== null && (
          <span
            className={`shrink-0 rounded-control border border-hairline px-2 py-1 font-mono text-small font-medium ${scoreStyle(score)}`}
            title="How worth applying this job is, out of 5"
          >
            {Number(score).toFixed(1)} / 5
          </span>
        )}
      </header>

      {!compact && (reasons.length > 0 || summary) && (
        <dl className="flex flex-col gap-1 border-t border-hairline pt-2">
          {reasons.length > 0 ? (
            reasons.map(([key, text]) => (
              <div key={key} className="grid grid-cols-[88px_1fr] items-baseline gap-2">
                <dt className="text-label font-medium text-ink-secondary">{REASON_LABELS[key] || key}</dt>
                <dd className="text-small">{text}</dd>
              </div>
            ))
          ) : (
            <p className="text-small">{summary}</p>
          )}
        </dl>
      )}
      {compact && summary && <p className="text-small text-ink-secondary">{summary}</p>}

      <footer className="flex flex-wrap items-center gap-2 border-t border-hairline pt-2">
        {job.id != null && (
          <button type="button" onClick={() => setKitOpen((v) => !v)} className={BTN_PRIMARY} aria-expanded={kitOpen}>
            {kitOpen ? "Close apply kit" : "Apply"}
          </button>
        )}
        {!demo && (
          <a href={job.source_url} target="_blank" rel="noreferrer" className={BTN_SECONDARY}>
            Open job page ↗
          </a>
        )}
        {job.id != null && !kitOpen && (
          <button type="button" onClick={saveForLater} className={BTN_TEXT}>
            Save for later
          </button>
        )}
        {saved && <span className="text-small text-ink-secondary">{saved}</span>}
      </footer>

      {kitOpen && <ApplyKit job={job} resumeId={resumeId} />}
    </article>
  );
}

function CopyButton({ text, label = "Copy" }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        } catch {
          // Clipboard blocked; the text is still selectable.
        }
      }}
      className={BTN_SECONDARY}
    >
      {done ? <Check {...ICON} /> : <Copy {...ICON} />}
      {done ? "Copied" : label}
    </button>
  );
}

const TABS = [
  { id: "cv", label: "Tailored CV" },
  { id: "letter", label: "Cover letter" },
  { id: "answers", label: "Application answers" },
  { id: "recruiter", label: "Recruiter message" },
];

/**
 * Everything needed to apply: a CV tailored to this job, a cover letter,
 * answers to common application questions, a note for the recruiter, and
 * one-click apply by email.
 */
function ApplyKit({ job, resumeId }) {
  const [kit, setKit] = useState(null);
  const [tab, setTab] = useState("letter");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const demo = isDemoJob(job);

  async function build() {
    setLoading(true);
    setError("");
    try {
      const made = await draftApplication({ job_id: job.id, resume_id: resumeId ? Number(resumeId) : null });
      setKit(made);
      return made;
    } catch (err) {
      setError(extractApiError(err, "Couldn't prepare the apply kit."));
      return null;
    } finally {
      setLoading(false);
    }
  }

  async function save(status) {
    try {
      await recordApplication({ job_id: job.id, status, cover_letter: kit?.cover_letter || null });
      setSaved(status);
    } catch (err) {
      setError(extractApiError(err, "Couldn't save it to your applications."));
    }
  }

  async function openAndMark() {
    window.open(job.source_url, "_blank", "noopener,noreferrer");
    await save("applied");
  }

  const emailApply = (
    <EmailApply job={job} resumeId={resumeId} kit={kit} buildKit={build} onSent={() => setSaved("emailed")} />
  );
  const savedNote = saved && saved !== "emailed" && (
    <p className="text-small text-on-accepted">
      {saved === "applied" ? "Marked as applied." : "Saved for later."} It's in Applications.
    </p>
  );

  if (!kit) {
    return (
      <section className="flex flex-col gap-3 rounded-control border border-hairline bg-paper p-3">
        <p className="text-small text-ink-secondary">
          Veyro writes a CV tailored to this job, a cover letter, answers to common application questions and a
          short note for the recruiter, from your resume. Nothing is sent until you choose to.
        </p>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={build} disabled={loading} className={BTN_PRIMARY}>
            {loading && <Loader2 {...ICON} className="animate-spin" />}
            {loading ? "Writing… about 15 s" : "Tailor CV & cover letter"}
          </button>
          {!demo && (
            <button type="button" onClick={openAndMark} className={BTN_TEXT}>
              Open job page & mark applied ↗
            </button>
          )}
        </div>
        {emailApply}
        {savedNote}
        {error && <p className="text-small text-rejected">{error}</p>}
      </section>
    );
  }

  const answersText = (kit.answers || []).map((a) => `${a.question}\n${a.answer}`).join("\n\n");
  const body = {
    cv: kit.tailored_resume,
    letter: kit.cover_letter,
    answers: answersText,
    recruiter: kit.recruiter_message,
  }[tab];

  return (
    <section className="flex flex-col gap-3 rounded-control border border-hairline bg-paper p-3">
      <div role="tablist" className="flex flex-wrap gap-4 border-b border-hairline">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={`-mb-px border-b-2 pb-2 text-small font-medium transition-colors duration-150 ${
              tab === t.id ? "border-primary text-ink" : "border-transparent text-ink-secondary hover:text-ink"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="max-h-80 overflow-y-auto rounded-control border border-hairline bg-surface p-3">
        {tab === "answers" ? (
          (kit.answers || []).map((a) => (
            <div key={a.question} className="mb-3 last:mb-0">
              <p className="text-small font-semibold">{a.question}</p>
              <p className="mt-0.5">{a.answer}</p>
            </div>
          ))
        ) : tab === "cv" ? (
          <Markdown>{body || "No tailored CV was returned."}</Markdown>
        ) : (
          <p className="whitespace-pre-wrap">{body || "Nothing was returned."}</p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <CopyButton text={body || ""} label={`Copy ${TABS.find((t) => t.id === tab).label.toLowerCase()}`} />
        <button type="button" onClick={() => save("saved")} className={BTN_TEXT}>
          Save for later
        </button>
        {!demo && (
          <button type="button" onClick={openAndMark} className={BTN_TEXT}>
            Open job page & mark applied ↗
          </button>
        )}
      </div>
      {emailApply}
      {savedNote}
      {error && <p className="text-small text-rejected">{error}</p>}
    </section>
  );
}

/**
 * One click: write the email (cover letter), attach the resume PDF, and open
 * it as a Gmail draft. Demo jobs go to the demo company's inbox.
 */
function EmailApply({ job, resumeId, kit, buildKit, onSent }) {
  const demo = isDemoJob(job);
  // Demo jobs list the demo company's inbox (Veyro's Gmail) in their description.
  const [to, setTo] = useState(() => findEmail(job.description));
  const [askEmail, setAskEmail] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  async function send() {
    setError("");
    setNote("");
    const recipient = to.trim();
    if (!recipient) {
      setAskEmail(true);
      return;
    }
    // Open the tab now, inside the click, so the browser doesn't block it.
    const tab = window.open("", "_blank");
    if (tab) tab.document.write("<p style='font-family:sans-serif'>Preparing your application email…</p>");
    setBusy(true);
    try {
      const ready = kit || (await buildKit());
      if (!ready) throw new Error("Couldn't write the application letter.");
      const subject = `Application for ${job.title}${job.company ? ` at ${job.company}` : ""}`;
      const body = `${ready.cover_letter}\n\nMy resume is attached.`;
      let pdf = null;
      const filename = "Resume.pdf";
      if (resumeId) {
        try {
          pdf = await getResumeFile(resumeId);
        } catch {
          pdf = null; // older uploads have no stored PDF
        }
      }
      let url;
      try {
        url = await createGmailDraft({
          to: recipient,
          subject,
          body,
          attachment: pdf ? { blob: pdf, filename } : null,
        });
        setNote(
          pdf
            ? "Opened in Gmail with your resume attached. Press Send there."
            : "Opened in Gmail. Your resume PDF wasn't stored; attach it before sending."
        );
      } catch (err) {
        if (!(err instanceof GmailNotConnected)) throw err;
        // Not connected: open a plain compose window and download the PDF to attach.
        url = gmailComposeUrl({ to: recipient, subject, body });
        if (pdf) downloadBlob(pdf, filename);
        setNote(
          `Opened Gmail with the message filled in.${pdf ? " Your resume was downloaded: attach it, then Send." : ""} ` +
            "Connect Gmail to attach it automatically."
        );
      }
      if (tab) tab.location.href = url;
      else window.open(url, "_blank");
      await recordApplication({
        job_id: job.id,
        status: "applied",
        applied_via: "email",
        contact_email: recipient,
        cover_letter: ready.cover_letter,
      });
      onSent?.();
    } catch (err) {
      tab?.close();
      setError(extractApiError(err, err.message || "Couldn't prepare the email."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-2 border-t border-hairline pt-3">
      <div className="flex flex-wrap items-end gap-2">
        {(askEmail || to) && (
          <label className="flex min-w-[220px] flex-1 flex-col gap-1">
            <span className="text-label font-medium text-ink-secondary">Send to</span>
            <input
              type="email"
              value={to}
              onChange={(e) => setTo(e.target.value)}
              placeholder="careers@company.in"
              className="rounded-control border border-hairline bg-surface px-2 py-1.5 font-mono text-small outline-none focus:border-primary"
            />
          </label>
        )}
        <button type="button" onClick={send} disabled={busy} className={BTN_PRIMARY}>
          {busy ? <Loader2 {...ICON} className="animate-spin" /> : <Mail {...ICON} />}
          {busy ? "Preparing email…" : "Apply by email"}
        </button>
      </div>
      {askEmail && !to && (
        <p className="text-small text-ink-secondary">This listing shows no email address. Enter the company's or recruiter's email.</p>
      )}
      <p className="text-small text-ink-secondary">
        {demo
          ? "Demo job: the company replies to your Gmail and to Messages in about 30 seconds."
          : "Opens a Gmail draft with your cover letter and resume PDF attached. Nothing is sent until you press Send in Gmail."}
      </p>
      {authEnabled && !getGmailToken() && (
        <p className="rounded-control border border-hairline bg-waiting-surface px-2 py-1.5 text-small text-on-waiting">
          Gmail isn't connected, so the PDF will be downloaded for you to attach.{" "}
          <button type="button" onClick={() => connectGmail()} className="font-medium underline">
            Connect Gmail
          </button>
        </p>
      )}
      {note && <p className="text-small text-on-accepted">{note}</p>}
      {error && <p className="text-small text-rejected">{error}</p>}
    </div>
  );
}

const MORE_STEP = 15; // more jobs shown per "Show more" press

/** The scan summary, the best jobs, every other job found, and the filtered ones. */
export function JobResults({ results, resumeId }) {
  const [showSkipped, setShowSkipped] = useState(false);
  const [moreShown, setMoreShown] = useState(MORE_STEP);
  const recs = results.recommendations || [];
  const more = results.more_jobs || [];
  const skipped = results.skipped || [];
  const threshold = results.min_fit_score || 4;
  const searchable = (results.source_statuses || []).filter((s) => s.status !== "search_link_only");
  const working = searchable.filter((s) => s.status === "ok").map((s) => s.display_name.split(" (")[0]);
  const missingFeeds = searchable
    .filter((s) => s.status === "unconfigured")
    .map((s) => s.display_name.split(" (")[0]);

  const summary = [
    `${results.scanned_count || 0} scanned`,
    `${recs.length} worth applying (${threshold}/5+)`,
    more.length && `${more.length} more below`,
    skipped.length && `${skipped.length} filtered out`,
    working.length && `Sources: ${working.join(", ")}`,
  ].filter(Boolean);

  return (
    <div className="mt-3 flex flex-col gap-4">
      <p className="font-mono text-label text-ink-secondary">{summary.join(" · ")}</p>

      {recs.length > 0 && (
        <section aria-label="Worth applying" className="flex flex-col gap-3">
          {recs.map((rec, i) => (
            <JobCard key={rec.job.id || rec.job.source_url || i} rec={rec} resumeId={resumeId} />
          ))}
        </section>
      )}

      {more.length > 0 && (
        <section aria-label="More jobs" className="flex flex-col gap-3">
          <h3 className="text-small font-semibold">
            {recs.length ? "More jobs" : "Jobs found"}{" "}
            <span className="font-mono font-normal text-ink-secondary">({more.length})</span>
          </h3>
          {more.slice(0, moreShown).map((rec, i) => (
            <JobCard key={rec.job.id || rec.job.source_url || `more-${i}`} rec={rec} resumeId={resumeId} compact />
          ))}
          {more.length > moreShown && (
            <button
              type="button"
              onClick={() => setMoreShown((n) => n + MORE_STEP)}
              className="w-full rounded-control border border-hairline bg-surface py-2 text-small font-medium transition-colors duration-150 hover:bg-surface-subtle"
            >
              Show {Math.min(MORE_STEP, more.length - moreShown)} more
            </button>
          )}
        </section>
      )}

      {skipped.length > 0 && (
        <div>
          <button
            type="button"
            onClick={() => setShowSkipped((v) => !v)}
            className="inline-flex items-center gap-1 text-small text-ink-secondary hover:text-ink"
            aria-expanded={showSkipped}
          >
            {showSkipped ? <ChevronDown {...ICON} /> : <ChevronRight {...ICON} />}
            {skipped.length} filtered out
          </button>
          {showSkipped && (
            <ul className="mt-2 flex flex-col border-t border-hairline">
              {skipped.map((j) => (
                <li key={j.source_url} className="flex gap-3 border-b border-hairline py-2 text-small">
                  <span className="w-12 shrink-0 font-mono text-ink-secondary">{Number(j.fit_score).toFixed(1)}</span>
                  <span className="min-w-0">
                    <a href={j.source_url} target="_blank" rel="noreferrer" className="hover:underline">
                      {j.title}
                      {j.company ? ` · ${j.company}` : ""}
                    </a>
                    {j.summary && <span className="block text-ink-secondary">{j.summary}</span>}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {missingFeeds.length > 0 && (
        <p className="text-small text-ink-secondary">
          More jobs available: add keys for {missingFeeds.join(" and ")} in Settings.
        </p>
      )}
    </div>
  );
}
