import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { extractApiError, listApplications, updateApplication } from "../api/veyroApi";
import { EmailInterviewer, InterviewDetails } from "./InterviewEmail";
import { DemoBadge, SourceDot } from "./JobCard";
import Sheet from "./Sheet";

const STATUSES = ["saved", "applied", "interview", "offer", "accepted", "rejected"];
const TABS = [
  { id: "real", label: "Real" },
  { id: "demo", label: "Demo" },
];
const STATUS_STYLE = {
  accepted: "bg-accepted-surface text-on-accepted",
  offer: "bg-accepted-surface text-on-accepted",
  rejected: "bg-rejected-surface text-on-rejected",
  interview: "bg-interview-surface text-on-interview",
  applied: "bg-surface text-ink",
  saved: "bg-paper text-ink-secondary",
};

function shortDate(text) {
  return new Date(text).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

/** Applications from the job cards, real and demo kept in separate tabs. */
// Mounted only while open, so it loads fresh data each time it opens.
export default function ApplicationsDrawer({ onClose }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [openLetter, setOpenLetter] = useState(null);
  const [tab, setTab] = useState(null); // null until loaded: then the tab that has items

  const waitingForReply = items.some((a) => a.is_demo && a.status === "applied" && a.reply_due_at);

  useEffect(() => {
    let active = true;
    const load = () =>
      listApplications()
        .then((data) => {
          if (!active) return;
          setItems(data || []);
          setTab((t) => t || ((data || []).some((a) => !a.is_demo) ? "real" : "demo"));
        })
        .catch((err) => active && setError(extractApiError(err, "Could not load applications.")))
        .finally(() => active && setLoading(false));
    load();
    // While a demo company's reply is on its way, check every few seconds.
    const timer = waitingForReply ? setInterval(load, 4000) : null;
    return () => {
      active = false;
      if (timer) clearInterval(timer);
    };
  }, [waitingForReply]);

  async function changeStatus(id, status) {
    try {
      const updated = await updateApplication(id, { status });
      setItems((prev) => prev.map((a) => (a.id === id ? updated : a)));
    } catch (err) {
      setError(extractApiError(err, "Could not update the status."));
    }
  }

  const count = (id) => items.filter((a) => (id === "demo" ? a.is_demo : !a.is_demo)).length;
  const shown = items.filter((a) => (tab === "demo" ? a.is_demo : !a.is_demo));
  // Saved-for-later jobs get their own section below the applications.
  const applied = shown.filter((a) => a.status !== "saved");
  const saved = shown.filter((a) => a.status === "saved");

  function renderRow(app) {
          const waiting = app.is_demo && app.status === "applied" && app.reply_due_at;
          return (
            <li key={app.id} className="flex flex-col gap-3 border-b border-hairline bg-surface px-5 py-4">
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 flex-col gap-0.5">
                  <p className="flex items-center gap-2 font-semibold">
                    <SourceDot demo={app.is_demo} />
                    <span>{app.title}</span>
                    {app.is_demo && <DemoBadge />}
                  </p>
                  <p className="text-small text-ink-secondary">
                    {[app.company, app.location].filter(Boolean).join(" · ") || "Company not listed"}
                  </p>
                  <p className="font-mono text-label text-ink-secondary">
                    {app.applied_via === "email"
                      ? `Applied by email${app.contact_email ? ` to ${app.contact_email}` : ""} · `
                      : ""}
                    {shortDate(app.updated_at)}
                  </p>
                </div>
                <select
                  value={app.status}
                  onChange={(e) => changeStatus(app.id, e.target.value)}
                  aria-label="Status"
                  className={`shrink-0 rounded-control border border-hairline px-2 py-1 text-label font-medium capitalize outline-none focus:border-primary ${
                    STATUS_STYLE[app.status] || "bg-surface text-ink"
                  }`}
                >
                  {STATUSES.map((s) => (
                    <option key={s} value={s} className="bg-surface text-ink">
                      {s}
                    </option>
                  ))}
                </select>
              </div>

              {waiting && (
                <p className="inline-flex items-center gap-2 text-small text-on-waiting">
                  <Loader2 size={14} strokeWidth={1.5} className="animate-spin" /> Waiting for the company's reply…
                </p>
              )}
              <InterviewDetails app={app} />
              {app.interview_at && <EmailInterviewer app={app} />}
              {app.notes && !app.interview_at && (
                <blockquote
                  className={`rounded-control border border-hairline px-3 py-2 text-small ${
                    STATUS_STYLE[app.status] || "bg-paper text-ink"
                  }`}
                >
                  {app.notes}
                </blockquote>
              )}

              <div className="flex gap-4 text-small">
                {app.cover_letter && (
                  <button
                    type="button"
                    onClick={() => setOpenLetter(openLetter === app.id ? null : app.id)}
                    className="font-medium text-primary hover:underline"
                  >
                    {openLetter === app.id ? "Hide cover letter" : "Cover letter"}
                  </button>
                )}
                {!app.is_demo && (
                  <a href={app.source_url} target="_blank" rel="noreferrer" className="font-medium text-primary hover:underline">
                    Open listing ↗
                  </a>
                )}
              </div>
              {openLetter === app.id && (
                <p className="whitespace-pre-wrap rounded-control border border-hairline bg-paper p-3 text-small">
                  {app.cover_letter}
                </p>
              )}
            </li>
          );
        }

  return (
    <Sheet
      title="Applications"
      onClose={onClose}
      toolbar={
        <div role="tablist" className="inline-flex rounded-control border border-hairline bg-paper p-0.5">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={`inline-flex items-center gap-2 rounded-[5px] px-3 py-1 text-small font-medium transition-colors duration-150 ${
                tab === t.id ? "border border-hairline bg-surface text-ink" : "border border-transparent text-ink-secondary hover:text-ink"
              }`}
            >
              <SourceDot demo={t.id === "demo"} />
              {t.label} <span className="font-mono text-label text-ink-secondary">{count(t.id)}</span>
            </button>
          ))}
        </div>
      }
    >
      {loading && <p className="px-5 py-4 text-small text-ink-secondary">Loading…</p>}
      {error && <p className="px-5 py-4 text-small text-rejected">{error}</p>}
      {!loading && !error && shown.length === 0 && (
        <p className="px-5 py-6 text-small text-ink-secondary">
          {tab === "demo"
            ? "No demo applications. Open Demo jobs to load samples or apply to one."
            : "Nothing yet. Ask for jobs in the chat, then press Apply on a job."}
        </p>
      )}
      {applied.length > 0 && (
        <section aria-label="Applied">
          <h3 className="border-b border-hairline bg-paper px-5 py-2 text-label font-medium text-ink-secondary">
            Applied <span className="font-mono">({applied.length})</span>
          </h3>
          <ul className="flex flex-col">{applied.map(renderRow)}</ul>
        </section>
      )}
      {saved.length > 0 && (
        <section aria-label="Saved for later">
          <h3 className="border-b border-hairline bg-paper px-5 py-2 text-label font-medium text-ink-secondary">
            Saved for later <span className="font-mono">({saved.length})</span>
          </h3>
          <ul className="flex flex-col">{saved.map(renderRow)}</ul>
        </section>
      )}
    </Sheet>
  );
}
