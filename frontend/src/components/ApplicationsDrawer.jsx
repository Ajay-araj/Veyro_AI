import { useEffect, useState } from "react";
import { ExternalLink, Loader2, Mail, X } from "lucide-react";
import { extractApiError, listApplications, updateApplication } from "../api/veyroApi";
import { EmailInterviewer, InterviewDetails } from "./InterviewEmail";
import { SourceDot } from "./JobCard";

const STATUSES = ["saved", "applied", "interview", "offer", "accepted", "rejected"];
const TABS = [
  { id: "real", label: "Real" },
  { id: "demo", label: "Demo" },
];
const STATUS_STYLE = {
  accepted: "border-green-500/40 bg-green-500/15 text-green-300",
  offer: "border-green-500/40 bg-green-500/15 text-green-300",
  rejected: "border-red-500/40 bg-red-500/10 text-red-300",
  interview: "border-blue-500/40 bg-blue-500/10 text-blue-300",
};

/** Side drawer: applications from the job cards, real and demo kept in separate tabs. */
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

  const shown = items.filter((a) => (tab === "demo" ? a.is_demo : !a.is_demo));

  return (
    <>
      <div onClick={onClose} className="fixed inset-0 z-30 bg-black/60" />
      <aside className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-white/10 bg-[#0d111d]">
        <div className="flex items-center justify-between border-b border-white/10 p-4">
          <h2 className="text-base font-semibold">My applications</h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-gray-400 hover:bg-white/10"
            aria-label="Close applications"
          >
            <X size={18} />
          </button>
        </div>
        <div className="flex gap-1 border-b border-white/10 px-4 py-2">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-xs ${
                tab === t.id ? "bg-white/10 text-white" : "text-gray-400 hover:text-gray-200"
              }`}
            >
              <SourceDot demo={t.id === "demo"} />
              {t.label} ({items.filter((a) => (t.id === "demo" ? a.is_demo : !a.is_demo)).length})
            </button>
          ))}
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {loading && <p className="text-sm text-gray-400">Loading...</p>}
          {error && <p className="text-sm text-red-300">{error}</p>}
          {!loading && !error && shown.length === 0 && (
            <p className="text-sm text-gray-400">
              {tab === "demo"
                ? "No demo applications. Open Demo jobs to load samples or apply to one."
                : "Nothing yet. Ask the agent to find jobs, then press Apply on a job card."}
            </p>
          )}
          {shown.map((app) => {
            const waiting = app.is_demo && app.status === "applied" && app.reply_due_at;
            return (
              <div key={app.id} className="rounded-xl border border-white/10 bg-[#111827] p-3 text-sm">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="flex items-center gap-2 font-medium text-white">
                      <SourceDot demo={app.is_demo} />
                      <span>{app.title}</span>
                    </p>
                    <p className="text-xs text-gray-400">
                      {[app.company, app.location].filter(Boolean).join(" · ") || "Company not listed"}
                    </p>
                    <p className="text-[11px] text-gray-500">
                      {app.applied_via === "email"
                        ? `Applied by email${app.contact_email ? ` to ${app.contact_email}` : ""} · `
                        : ""}
                      Updated {String(app.updated_at).slice(0, 10)}
                    </p>
                  </div>
                  <select
                    value={app.status}
                    onChange={(e) => changeStatus(app.id, e.target.value)}
                    className={`rounded-lg border px-2 py-1 text-xs capitalize ${
                      STATUS_STYLE[app.status] || "border-white/10 bg-[#080b14] text-gray-200"
                    }`}
                  >
                    {STATUSES.map((s) => (
                      <option key={s} value={s} className="bg-[#080b14] text-gray-200">
                        {s}
                      </option>
                    ))}
                  </select>
                </div>
                {waiting && (
                  <p className="mt-2 inline-flex items-center gap-1.5 text-xs text-yellow-300/90">
                    <Loader2 size={12} className="animate-spin" /> Waiting for the company's reply...
                  </p>
                )}
                <InterviewDetails app={app} />
                {app.interview_at && <EmailInterviewer app={app} />}
                {app.notes && !app.interview_at && (
                  <p
                    className={`mt-2 flex gap-1.5 rounded-lg border p-2 text-xs ${
                      STATUS_STYLE[app.status] || "border-white/10 text-gray-200"
                    }`}
                  >
                    <Mail size={13} className="mt-0.5 shrink-0" />
                    <span>{app.notes}</span>
                  </p>
                )}
                <div className="mt-2 flex gap-3 text-xs">
                  {!app.is_demo && (
                    <a
                      href={app.source_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-blue-300 hover:underline"
                    >
                      Open listing <ExternalLink size={11} />
                    </a>
                  )}
                  {app.cover_letter && (
                    <button
                      type="button"
                      onClick={() => setOpenLetter(openLetter === app.id ? null : app.id)}
                      className="text-gray-300 hover:underline"
                    >
                      {openLetter === app.id ? "Hide cover letter" : "Cover letter"}
                    </button>
                  )}
                </div>
                {openLetter === app.id && (
                  <p className="mt-2 whitespace-pre-wrap rounded-lg bg-[#080b14] p-2 text-xs text-gray-200">
                    {app.cover_letter}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      </aside>
    </>
  );
}
