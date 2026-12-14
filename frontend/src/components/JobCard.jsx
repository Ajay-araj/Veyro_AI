import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, ChevronRight, Copy, Loader2, Mail, Paperclip } from "lucide-react";
import {
  extractApiError,
  findCompanyContact,
  getResumeFile,
  recordApplication,
  sendApplicationEmail,
  writeApplicationLetter,
} from "../api/veyroApi";
import { authEnabled, connectGmail, getGmailToken } from "../auth/supabase";
import { GmailApiDisabled, GmailNotConnected, createGmailDraft, gmailComposeUrl } from "../mail/gmail";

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

/** Amber "Demo" tag on sample jobs and applications, so they're never taken for real ones. */
export function DemoBadge() {
  return (
    <span
      className="shrink-0 rounded border border-waiting/40 bg-waiting-surface px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-on-waiting"
      title="Demo data: a sample job, not a real opening"
    >
      Demo
    </span>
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
            {demo && <DemoBadge />}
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

/** Where the suggested email came from, and other addresses to pick from. */
function ContactHint({ contact, to, onPick }) {
  if (!contact) {
    return (
      <p className="flex items-center gap-1.5 text-small text-ink-secondary">
        <Loader2 size={14} strokeWidth={1.5} className="animate-spin" /> Finding the company's email…
      </p>
    );
  }
  // Once changed, the note is about the suggestions, not the address typed in.
  const changed = contact.email && to !== contact.email;
  const text = changed ? "Suggested for this company:" : {
    listing: "Found in the job listing.",
    website: `Found on the company's website (${contact.website}). Check it's the right company.`,
    guess: `${contact.website} doesn't list an email. These are common addresses we haven't confirmed, so the job page is safer:`,
    none: "We couldn't find this company's email. Apply on the job page, or type the address if you know it.",
  }[contact.source];
  const others = [contact.email, ...(contact.suggestions || [])].filter((email) => email && email !== to);
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-small text-ink-secondary">
      <span>{text}</span>
      {others.map((email) => (
        <button
          key={email}
          type="button"
          onClick={() => onPick(email)}
          className="rounded border border-hairline px-1.5 py-0.5 font-mono text-label text-ink hover:border-primary"
        >
          {email}
        </button>
      ))}
    </div>
  );
}

/**
 * Apply to one job: Veyro writes the application letter (editable) and gets the
 * resume PDF ready as soon as this opens, so "Apply by email" goes straight to
 * a Gmail draft with the resume attached. Real jobs can also be applied to on
 * the job's own page.
 */
function ApplyKit({ job, resumeId }) {
  const demo = isDemoJob(job);
  const [subject, setSubject] = useState(`Application for ${job.title}${job.company ? ` at ${job.company}` : ""}`);
  const [letter, setLetter] = useState("");
  const [resumeFile, setResumeFile] = useState(null); // { blob, filename } or null
  const [preparing, setPreparing] = useState(true);
  const [to, setTo] = useState("");
  // Where the suggested address came from: { email, source, website, suggestions }; null while looking.
  const [contact, setContact] = useState(null);
  const toTouched = useRef(false); // once the person types, the suggestion never overwrites it
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  // Why the resume couldn't be attached, and what to do: { kind: "permission" | "api", text }.
  const [blocked, setBlocked] = useState(null);
  const [sent, setSent] = useState(false);
  const [copyUrl, setCopyUrl] = useState(null);
  const [error, setError] = useState("");

  // Start writing the letter and fetching the PDF right away, in parallel.
  useEffect(() => {
    let active = true;
    const id = resumeId ? Number(resumeId) : null;
    Promise.all([
      writeApplicationLetter({ job_id: job.id, resume_id: id }),
      id ? getResumeFile(id).catch(() => null) : Promise.resolve(null),
    ])
      .then(([written, file]) => {
        if (!active) return;
        setSubject(written.subject || subject);
        setLetter(written.letter || "");
        setResumeFile(file);
      })
      .catch((err) => active && setError(extractApiError(err, "Couldn't write the application letter.")))
      .finally(() => active && setPreparing(false));
    return () => {
      active = false;
    };
    // Prepared once per opening of the panel.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.id, resumeId]);

  // Find the company's email and fill it in; it stays editable.
  useEffect(() => {
    let active = true;
    findCompanyContact(job.id)
      .then((found) => {
        if (!active) return;
        setContact(found);
        if (found.email && !toTouched.current) setTo(found.email);
      })
      .catch(() => active && setContact({ source: "none", suggestions: [] }));
    return () => {
      active = false;
    };
  }, [job.id]);

  function changeTo(value) {
    toTouched.current = true;
    setTo(value);
  }

  async function record(status, extra = {}) {
    await recordApplication({ job_id: job.id, status, cover_letter: letter || null, ...extra });
  }

  // With Gmail permission (the Google app's test users), the email opens as a
  // draft in the person's own Gmail. Everyone else: Veyro sends it from its own
  // Gmail with the resume attached, replies going to the person, who gets a copy.
  const ownGmail = authEnabled && Boolean(getGmailToken());

  async function applyByEmail() {
    setError("");
    setNote("");
    setBlocked(null);
    const recipient = to.trim();
    if (!recipient) {
      setError("Enter the company's or recruiter's email address.");
      return;
    }
    // The own-Gmail draft opens in a new tab: open it inside the click so the
    // browser allows it. Sending through Veyro stays on this page.
    const tab = ownGmail ? window.open("", "_blank") : null;
    if (tab) tab.document.write("<p style='font-family:sans-serif;color:#6b675d'>Opening Gmail…</p>");
    setBusy(true);
    try {
      if (ownGmail) {
        try {
          const attachment = resumeFile ? { blob: resumeFile.blob, filename: resumeFile.filename } : null;
          const url = await createGmailDraft({ to: recipient, subject, body: letter, attachment });
          if (tab) tab.location.href = url;
          setNote("Gmail is open with your letter and resume attached. Press Send there.");
          await record("applied", { applied_via: "email", contact_email: recipient });
          return;
        } catch (err) {
          if (!(err instanceof GmailNotConnected || err instanceof GmailApiDisabled)) throw err;
          // Gmail permission gone: send through Veyro instead.
        }
      }
      const result = await sendApplicationEmail({
        job_id: job.id,
        resume_id: resumeId ? Number(resumeId) : null,
        to: recipient,
        subject,
        body: letter,
      });
      tab?.close();
      setSent(true);
      setCopyUrl(result.gmail_url || null);
      setNote(
        result.attached
          ? `Application sent to ${recipient} with your resume attached. Replies come straight to your email.`
          : `Application sent to ${recipient}. Your resume's PDF isn't stored, so it wasn't attached; upload it again in the chat.`
      );
    } catch (err) {
      tab?.close();
      setError(extractApiError(err, err.message || "Couldn't send the application."));
    } finally {
      setBusy(false);
    }
  }

  /** The letter in Gmail without the attachment, if the person still wants it. */
  async function openWithoutAttachment() {
    window.open(gmailComposeUrl({ to: to.trim(), subject, body: letter }), "_blank");
    setBlocked(null);
    setNote("Gmail is open with your letter. Attach your resume there before sending.");
    try {
      await record("applied", { applied_via: "email", contact_email: to.trim() });
    } catch {
      // the email itself is what matters
    }
  }

  async function openJobPage() {
    window.open(job.source_url, "_blank", "noopener,noreferrer");
    try {
      await record("applied", { applied_via: "link" });
      setNote("Marked as applied. It's in Applications.");
    } catch (err) {
      setError(extractApiError(err, "Couldn't save it to your applications."));
    }
  }

  async function saveForLater() {
    try {
      await record("saved");
      setNote("Saved for later. It's in Applications.");
    } catch (err) {
      setError(extractApiError(err, "Couldn't save it."));
    }
  }

  return (
    <section className="flex flex-col gap-3 rounded-control border border-hairline bg-paper p-3">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-small font-semibold">Application letter</h4>
        {letter && <CopyButton text={letter} label="Copy" />}
      </div>

      {preparing ? (
        <p className="flex items-center gap-2 rounded-control border border-hairline bg-surface p-3 text-small text-ink-secondary">
          <Loader2 {...ICON} className="animate-spin" /> Writing your application letter…
        </p>
      ) : (
        <>
          <p className="font-mono text-label text-ink-secondary">Subject: {subject}</p>
          <textarea
            value={letter}
            onChange={(e) => setLetter(e.target.value)}
            rows={10}
            aria-label="Application letter"
            className="w-full resize-y rounded-control border border-hairline bg-surface p-3 text-small leading-relaxed outline-none focus:border-primary"
          />
          <p className="flex items-center gap-1.5 text-small text-ink-secondary">
            <Paperclip size={14} strokeWidth={1.5} />
            {resumeFile ? (
              <>
                <span className="font-mono text-ink">{resumeFile.filename}</span> will be attached
              </>
            ) : (
              "No stored resume PDF to attach. Upload your resume again in the chat to attach it."
            )}
          </p>
        </>
      )}

      {!demo && (
        <div className="flex flex-col gap-1">
          <label className="flex flex-col gap-1">
            <span className="text-label font-medium text-ink-secondary">Send to (you can change this)</span>
            <input
              type="email"
              value={to}
              onChange={(e) => changeTo(e.target.value)}
              placeholder={contact ? "careers@company.in" : "Finding the company's email…"}
              className="rounded-control border border-hairline bg-surface px-2 py-1.5 font-mono text-small outline-none focus:border-primary"
            />
          </label>
          <ContactHint contact={contact} to={to} onPick={changeTo} />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={applyByEmail} disabled={busy || preparing || !letter || sent} className={BTN_PRIMARY}>
          {busy ? <Loader2 {...ICON} className="animate-spin" /> : sent ? <Check {...ICON} /> : <Mail {...ICON} />}
          {busy ? (ownGmail ? "Opening Gmail…" : "Sending…") : sent ? "Application sent" : ownGmail ? "Apply by email" : "Send application"}
        </button>
        {!demo && (
          <button type="button" onClick={openJobPage} className={BTN_SECONDARY}>
            Open job page & mark applied ↗
          </button>
        )}
        <button type="button" onClick={saveForLater} className={BTN_TEXT}>
          Save for later
        </button>
      </div>

      <p className="text-small text-ink-secondary">
        {demo
          ? "Demo job: it goes to the demo company. Their reply reaches your Gmail and Messages in about 30 seconds."
          : ownGmail
            ? "Opens a draft in your Gmail with your resume attached. Nothing is sent until you press Send there."
            : "Sends now from Veyro with your resume attached. Replies come to your email, and you get a copy in your Gmail."}
      </p>
      {note && (
        <div className="flex flex-col gap-1 rounded-control border border-hairline bg-accepted-surface px-3 py-2 text-small text-on-accepted">
          <p className="flex items-center gap-1.5 font-medium">
            {sent && <Check size={14} strokeWidth={1.5} />}
            {note}
          </p>
          {copyUrl && (
            <p>
              Your copy reaches your Gmail in a few seconds.{" "}
              <a href={copyUrl} target="_blank" rel="noreferrer" className="font-medium underline">
                View your copy in Gmail ↗
              </a>{" "}
              (if it isn't in the inbox, check Spam and mark it "Not spam").
            </p>
          )}
        </div>
      )}
      {blocked && (
        <div className="flex flex-col gap-2 rounded-control border border-hairline bg-waiting-surface p-3 text-small text-on-waiting">
          <p>{blocked.text}</p>
          <div className="flex flex-wrap items-center gap-3">
            {blocked.kind === "permission" && (
              <button type="button" onClick={() => connectGmail()} className={BTN_PRIMARY}>
                Allow Gmail access
              </button>
            )}
            <button type="button" onClick={openWithoutAttachment} className="font-medium underline">
              Open Gmail without the attachment
            </button>
          </div>
        </div>
      )}
      {error && <p className="text-small text-rejected">{error}</p>}
    </section>
  );
}

/** The scan summary, the jobs picked for this request, demo jobs, and the filtered ones. */
export function JobResults({ results, resumeId }) {
  const [showSkipped, setShowSkipped] = useState(false);
  // The best jobs (4/5+) first, then the closest of the rest; up to 10 in all.
  const jobs = [...(results.recommendations || []), ...(results.more_jobs || [])];
  const skipped = results.skipped || [];
  const demoJobs = results.demo_jobs || [];
  const searchable = (results.source_statuses || []).filter((s) => s.status !== "search_link_only");
  const working = searchable.filter((s) => s.status === "ok").map((s) => s.display_name.split(" (")[0]);
  const missingFeeds = searchable
    .filter((s) => s.status === "unconfigured")
    .map((s) => s.display_name.split(" (")[0]);

  const summary = [
    `${results.scanned_count || 0} scanned`,
    `${jobs.length} shown`,
    working.length && `Sources: ${working.join(", ")}`,
  ].filter(Boolean);

  return (
    <div className="mt-3 flex flex-col gap-4">
      <p className="font-mono text-label text-ink-secondary">{summary.join(" · ")}</p>

      {jobs.length > 0 && (
        <section aria-label="Jobs" className="flex flex-col gap-3">
          {jobs.map((rec, i) => (
            <JobCard key={rec.job.id || rec.job.source_url || i} rec={rec} resumeId={resumeId} />
          ))}
          <p className="text-small text-ink-secondary">Want more? Ask "show me more jobs" and I'll find new ones.</p>
        </section>
      )}

      {demoJobs.length > 0 && (
        <section aria-label="Demo jobs" className="flex flex-col gap-3 border-t border-hairline pt-4">
          <div>
            <h3 className="flex items-center gap-2 text-small font-semibold">
              <SourceDot demo /> Demo jobs <span className="font-mono font-normal text-ink-secondary">({demoJobs.length})</span>
            </h3>
            <p className="text-small text-ink-secondary">
              Sample listings for trying the apply flow. Not real openings; the company's reply is simulated.
            </p>
          </div>
          {demoJobs.map((job) => (
            <JobCard key={`demo-${job.id}`} rec={{ job, fit_score: null, match_score: 0 }} resumeId={resumeId} compact />
          ))}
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
