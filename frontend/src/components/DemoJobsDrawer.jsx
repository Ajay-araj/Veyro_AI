import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { clearDemoData, extractApiError, getDemoJobs, seedDemoApplications } from "../api/veyroApi";
import { JobCard, SourceDot } from "./JobCard";
import Sheet from "./Sheet";

/**
 * Demo jobs for presenting Veyro, kept apart from real ones (amber dot).
 * Apply to one by email and the "company" replies in about 30 seconds.
 */
export default function DemoJobsDrawer({ resumeId, onClose, onOpenApplications }) {
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);

  useEffect(() => {
    let active = true;
    getDemoJobs()
      .then((data) => active && setJobs(data || []))
      .catch((err) => active && setMessage(extractApiError(err, "Could not load the demo jobs.")))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, []);

  async function run(kind) {
    setBusy(kind);
    setMessage("");
    setConfirmClear(false);
    try {
      if (kind === "seed") {
        const res = await seedDemoApplications();
        setMessage(
          res.added
            ? `Added ${res.added} sample applications: accepted, rejected, interview, and one waiting for a reply.`
            : "The sample applications are already there."
        );
      } else {
        const res = await clearDemoData();
        setMessage(`Removed ${res.removed} demo applications. Real applications were not touched.`);
      }
    } catch (err) {
      setMessage(extractApiError(err, "That didn't work. Try again."));
    } finally {
      setBusy("");
    }
  }

  return (
    <Sheet
      title="Demo jobs"
      titleAdornment={<SourceDot demo />}
      subtitle="Sample jobs for presenting the app. Amber dot = demo, green dot = real job."
      onClose={onClose}
      width="sm:max-w-[560px]"
      toolbar={
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => run("seed")}
              disabled={Boolean(busy)}
              className="inline-flex items-center gap-1.5 rounded-control border border-waiting bg-waiting-surface px-3 py-1.5 text-small font-medium text-on-waiting hover:bg-[#f6ecd6] disabled:opacity-50"
            >
              {busy === "seed" && <Loader2 size={14} strokeWidth={1.5} className="animate-spin" />}
              Load sample applications
            </button>
            <button
              type="button"
              onClick={onOpenApplications}
              className="rounded-control border border-hairline bg-surface px-3 py-1.5 text-small font-medium hover:bg-surface-subtle"
            >
              Open Applications
            </button>
            {confirmClear ? (
              <span className="ml-auto flex items-center gap-2 text-small">
                <span className="text-ink-secondary">Clear all demo data?</span>
                <button
                  type="button"
                  onClick={() => run("clear")}
                  disabled={Boolean(busy)}
                  className="rounded-control bg-rejected px-2 py-1 text-label font-medium text-white"
                >
                  Clear
                </button>
                <button type="button" onClick={() => setConfirmClear(false)} className="text-label text-ink-secondary hover:text-ink">
                  Cancel
                </button>
              </span>
            ) : (
              <button
                type="button"
                onClick={() => setConfirmClear(true)}
                disabled={Boolean(busy)}
                className="ml-auto rounded-control px-2 py-1.5 text-small font-medium text-ink-secondary hover:text-rejected"
              >
                Clear demo data
              </button>
            )}
          </div>
          {message && <p className="text-small text-ink-secondary">{message}</p>}
        </div>
      }
    >
      <div className="flex flex-col gap-3 p-5">
        {loading && <p className="text-small text-ink-secondary">Loading…</p>}
        {jobs.map((job) => (
          <JobCard key={job.id} rec={{ job, fit_score: null, match_score: 0 }} resumeId={resumeId} />
        ))}
      </div>
    </Sheet>
  );
}
