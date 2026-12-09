import { useState } from "react";
import { Check, ChevronDown, ChevronRight, Copy, ExternalLink, Loader2, Mail, Sparkles } from "lucide-react";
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

const isDemoJob = (job) => job?.source_name === "demo";

/** "Internship" or "Job" tag, so the two are never mixed up. */
function TypeBadge({ type }) {
  const intern = type === "internship";
  return (
    <span
      className={`shrink-0 rounded-md border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
        intern
          ? "border-purple-400/40 bg-purple-500/15 text-purple-200"
          : "border-sky-400/40 bg-sky-500/10 text-sky-200"
      }`}
    >
      {intern ? "Internship" : "Job"}
    </span>
  );
}

/** Yellow dot: demo data. Green dot: a real job fetched live from a job site. */
export function SourceDot({ demo, className = "" }) {
  return (
    <span
      className={`inline-block h-2 w-2 shrink-0 rounded-full ${demo ? "bg-yellow-400" : "bg-green-400"} ${className}`}
      title={demo ? "Demo data" : "Real job, fetched live"}
      aria-label={demo ? "Demo data" : "Real job"}
    />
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

function sourceLabel(name) {
  if (!name) return "";
  // JSearch listings are tagged "jsearch:LinkedIn"; show the original site.
  const [feed, publisher] = name.split(":");
  const site = publisher || feed;
  return SITE_NAMES[site.toLowerCase()] || site.charAt(0).toUpperCase() + site.slice(1);
}

// Jobspipe names sites in lower case ("linkedin"); show them properly.
const SITE_NAMES = { linkedin: "LinkedIn", indeed: "Indeed", jsearch: "JSearch", jobspipe: "Jobspipe" };

function scoreStyle(score) {
  if (score >= 4) return "border-green-500/40 bg-green-500/15 text-green-300";
  if (score >= 3) return "border-yellow-500/40 bg-yellow-500/10 text-yellow-300";
  return "border-white/10 bg-white/5 text-gray-400";
}

const REASON_LABELS = { role: "Role", skills: "Skills", experience: "Experience", salary: "Salary" };

/** One job worth applying to: score out of 5, why, and the apply kit. */
export function JobCard({ rec, resumeId }) {
  const [kitOpen, setKitOpen] = useState(false);
  const job = rec.job;
  const demo = isDemoJob(job);
  const score = rec.fit_score ?? (demo ? null : 1 + (4 * (rec.match_score || 0)) / 100);
  const salary = formatSalary(job);
  const reasons = Object.entries(rec.fit_reasons || {});

  return (
    <div className="rounded-2xl border border-white/10 bg-[#0f1523] p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h4 className="flex items-center gap-2 text-[15px] font-semibold leading-snug text-white">
            <SourceDot demo={demo} />
            <span>{job.title}</span>
            <TypeBadge type={job.employment_type} />
          </h4>
          <p className="mt-0.5 text-xs text-gray-400">
            {[job.company, job.location, salary].filter(Boolean).join(" · ")}
          </p>
          <p className="mt-0.5 text-[11px] text-gray-500">
            {sourceLabel(job.source_name)}
            {job.posted_date ? ` · posted ${job.posted_date.slice(0, 10)}` : ""}
          </p>
        </div>
        {score !== null && (
          <span
            className={`shrink-0 rounded-xl border px-2.5 py-1 text-sm font-bold ${scoreStyle(score)}`}
            title="How worth applying this job is, out of 5"
          >
            {Number(score).toFixed(1)}/5
          </span>
        )}
      </div>

      {(rec.fit_summary || rec.recommendation_reason) && (
        <p className="mt-2.5 text-sm text-gray-200">{rec.fit_summary || rec.recommendation_reason}</p>
      )}

      {reasons.length > 0 && (
        <dl className="mt-2 grid gap-x-4 gap-y-1 text-xs sm:grid-cols-2">
          {reasons.map(([key, text]) => (
            <div key={key} className="flex gap-1.5">
              <dt className="shrink-0 text-gray-500">{REASON_LABELS[key] || key}:</dt>
              <dd className="text-gray-300">{text}</dd>
            </div>
          ))}
        </dl>
      )}

      {(rec.matching_skills?.length > 0 || rec.missing_skills?.length > 0) && (
        <div className="mt-2.5 flex flex-wrap gap-1.5 text-[11px]">
          {rec.matching_skills?.map((s) => (
            <span key={`m-${s}`} className="rounded-md bg-green-500/10 px-2 py-0.5 text-green-300">
              ✓ {s}
            </span>
          ))}
          {rec.missing_skills?.map((s) => (
            <span key={`x-${s}`} className="rounded-md bg-rose-500/10 px-2 py-0.5 text-rose-300">
              Learn: {s}
            </span>
          ))}
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center justify-end gap-2">
        <a
          href={job.source_url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs text-gray-300 hover:bg-white/5"
        >
          View job <ExternalLink size={12} />
        </a>
        {job.id != null && (
          <button
            type="button"
            onClick={() => setKitOpen((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-blue-500"
          >
            <Sparkles size={12} />
            {kitOpen ? "Hide apply kit" : "Apply"}
          </button>
        )}
      </div>

      {kitOpen && <ApplyKit job={job} resumeId={resumeId} />}
    </div>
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
      className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-blue-300 hover:bg-white/5"
    >
      {done ? <Check size={12} /> : <Copy size={12} />}
      {done ? "Copied" : label}
    </button>
  );
}

const TABS = [
  { id: "cv", label: "Tailored CV" },
  { id: "letter", label: "Cover letter" },
  { id: "answers", label: "Answers" },
  { id: "recruiter", label: "Recruiter message" },
];

/**
 * Everything needed to apply: a CV tailored to this job, a cover letter,
 * answers to common application questions, and a note for the recruiter.
 * Veyro can't submit on job sites, so the last step opens the job's own page.
 */
function ApplyKit({ job, resumeId }) {
  const [kit, setKit] = useState(null);
  const [tab, setTab] = useState("cv");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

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

  const emailApply = (
    <EmailApply job={job} resumeId={resumeId} kit={kit} buildKit={build} onSent={() => setSaved("emailed")} />
  );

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

  if (!kit) {
    return (
      <div className="mt-3 rounded-xl border border-white/10 bg-[#0b101b] p-3 text-sm">
        <p className="text-xs text-gray-400">
          Veyro will tailor your CV to this job and write the cover letter, answers to common
          application questions, and a short note to the recruiter. Nothing is sent anywhere.
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={build}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500 disabled:opacity-60"
          >
            {loading ? <Loader2 size={12} className="animate-spin" /> : <Sparkles size={12} />}
            {loading ? "Preparing (about 15 s)..." : "Prepare apply kit"}
          </button>
          <button
            type="button"
            onClick={openAndMark}
            className="rounded-lg px-3 py-1.5 text-xs text-gray-300 hover:bg-white/5"
          >
            Just open the job and mark applied
          </button>
        </div>
        {emailApply}
        {saved && saved !== "emailed" && <p className="mt-2 text-xs text-green-300">Marked as {saved}.</p>}
        {error && <p className="mt-2 text-xs text-red-300">{error}</p>}
      </div>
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
    <div className="mt-3 rounded-xl border border-blue-500/30 bg-[#0b101b] p-3 text-sm">
      <div className="flex flex-wrap gap-1 border-b border-white/10 pb-2">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`rounded-lg px-2.5 py-1 text-xs ${
              tab === t.id ? "bg-white/10 text-white" : "text-gray-400 hover:text-gray-200"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="mt-2 max-h-80 overflow-y-auto pr-1">
        {tab === "answers" ? (
          (kit.answers || []).map((a) => (
            <div key={a.question} className="mb-3">
              <p className="text-xs font-semibold text-gray-300">{a.question}</p>
              <p className="mt-0.5 text-gray-200">{a.answer}</p>
            </div>
          ))
        ) : tab === "cv" ? (
          <Markdown>{body || "No tailored CV was returned."}</Markdown>
        ) : (
          <p className="whitespace-pre-wrap text-gray-200">{body || "Nothing was returned."}</p>
        )}
      </div>

      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-2">
        <CopyButton text={body || ""} label={`Copy ${TABS.find((t) => t.id === tab).label.toLowerCase()}`} />
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => save("saved")}
            className="rounded-lg px-3 py-1.5 text-xs text-gray-300 hover:bg-white/5"
          >
            Save for later
          </button>
          <button
            type="button"
            onClick={openAndMark}
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500"
          >
            Open job page & mark applied <ExternalLink size={12} />
          </button>
        </div>
      </div>
      {emailApply}
      {saved && saved !== "emailed" && (
        <p className="mt-2 text-xs text-green-300">
          {saved === "applied" ? "Marked as applied." : "Saved for later."} It's in Applications.
        </p>
      )}
      {error && <p className="mt-2 text-xs text-red-300">{error}</p>}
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

  return (
    <div className="mt-3 space-y-3">
      <p className="text-xs text-gray-400">
        Scanned {results.scanned_count || 0} jobs
        {working.length ? ` from ${working.join(", ")}` : ""} · {recs.length} worth applying (
        {threshold}/5 or more)
        {more.length ? ` · ${more.length} more listed below` : ""}
        {skipped.length ? ` · ${skipped.length} filtered out` : ""}
      </p>

      {recs.map((rec, i) => (
        <JobCard key={rec.job.id || rec.job.source_url || i} rec={rec} resumeId={resumeId} />
      ))}

      {more.length > 0 && (
        <div className="space-y-3 pt-1">
          <p className="text-xs font-medium text-gray-300">
            {recs.length ? "More jobs" : "Jobs found"} ({more.length})
          </p>
          {more.slice(0, moreShown).map((rec, i) => (
            <JobCard key={rec.job.id || rec.job.source_url || `more-${i}`} rec={rec} resumeId={resumeId} />
          ))}
          {more.length > moreShown && (
            <button
              type="button"
              onClick={() => setMoreShown((n) => n + MORE_STEP)}
              className="w-full rounded-lg border border-white/10 py-2 text-xs text-gray-300 hover:bg-white/5"
            >
              Show {Math.min(MORE_STEP, more.length - moreShown)} more of {more.length - moreShown}
            </button>
          )}
        </div>
      )}

      {skipped.length > 0 && (
        <div>
          <button
            type="button"
            onClick={() => setShowSkipped((v) => !v)}
            className="inline-flex items-center gap-1 text-xs text-gray-400 hover:text-gray-200"
          >
            {showSkipped ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
            {skipped.length} filtered out
          </button>
          {showSkipped && (
            <ul className="mt-1.5 space-y-1 text-xs text-gray-400">
              {skipped.map((j) => (
                <li key={j.source_url}>
                  <span className="text-gray-300">{Number(j.fit_score).toFixed(1)}/5</span>{" "}
                  <a href={j.source_url} target="_blank" rel="noreferrer" className="hover:underline">
                    {j.title}
                    {j.company ? ` · ${j.company}` : ""}
                  </a>
                  {j.summary ? ` · ${j.summary}` : ""}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {missingFeeds.length > 0 && (
        <p className="text-[11px] text-gray-500">
          More jobs available: add keys for {missingFeeds.join(" and ")} in Settings.
        </p>
      )}
    </div>
  );
}

/**
 * One click: write the email (cover letter), attach the resume PDF, and open
 * it as a Gmail draft. Demo jobs send to your own inbox.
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
    if (tab) tab.document.write("<p style='font-family:sans-serif'>Preparing your application email...</p>");
    setBusy(true);
    try {
      const ready = kit || (await buildKit());
      if (!ready) throw new Error("Couldn't write the application letter.");
      const subject = `Application for ${job.title}${job.company ? ` at ${job.company}` : ""}`;
      const body = `${ready.cover_letter}\n\nMy resume is attached.`;
      let pdf = null;
      let filename = "Resume.pdf";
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
            "Connect Gmail (Settings) to attach it automatically."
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
    <div className="mt-2 border-t border-white/10 pt-2">
      {askEmail && !to && (
        <p className="mb-1 text-[11px] text-gray-400">
          This listing shows no email address. Enter the company's or recruiter's email:
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {(askEmail || to) && (
          <input
            type="email"
            value={to}
            onChange={(e) => setTo(e.target.value)}
            placeholder="hr@company.com"
            className="min-w-0 flex-1 rounded-lg border border-white/10 bg-[#080b14] px-2 py-1.5 text-xs text-gray-100 outline-none focus:border-blue-500"
          />
        )}
        <button
          type="button"
          onClick={send}
          disabled={busy}
          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-60"
        >
          {busy ? <Loader2 size={12} className="animate-spin" /> : <Mail size={12} />}
          {busy ? "Preparing email..." : "Apply by email"}
        </button>
        {authEnabled && !getGmailToken() && (
          <button
            type="button"
            onClick={() => connectGmail()}
            className="text-[11px] text-blue-300 hover:underline"
            title="Lets Veyro create Gmail drafts with your resume attached"
          >
            Connect Gmail to attach the PDF
          </button>
        )}
      </div>
      {demo && (
        <p className="mt-1 text-[11px] text-yellow-300/80">
          Demo job: send it to the demo company ({to || "Veyro's inbox"}). About 30 s later the company
          replies to your Gmail and to Messages, with an interview date if you're selected.
        </p>
      )}
      {note && <p className="mt-1 text-xs text-green-300">{note}</p>}
      {error && <p className="mt-1 text-xs text-red-300">{error}</p>}
    </div>
  );
}
