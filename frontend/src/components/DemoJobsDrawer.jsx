import { useEffect, useState } from "react";
import { Loader2, X } from "lucide-react";
import { clearDemoData, extractApiError, getDemoJobs, seedDemoApplications } from "../api/veyroApi";
import { JobCard, SourceDot } from "./JobCard";

/**
 * Demo jobs for presenting Veyro, kept apart from real ones (yellow dot).
 * Apply to one by email and the "company" replies in about 30 seconds.
 */
export default function DemoJobsDrawer({ resumeId, onClose, onOpenApplications }) {
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");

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
    try {
      if (kind === "seed") {
        const res = await seedDemoApplications();
        setMessage(
          res.added
            ? `Added ${res.added} sample applications (accepted, rejected, interview, waiting for a reply).`
            : "The sample applications are already there."
        );
      } else {
        const res = await clearDemoData();
        setMessage(`Removed ${res.removed} demo application(s). Real applications were not touched.`);
      }
    } catch (err) {
      setMessage(extractApiError(err, "That didn't work. Try again."));
    } finally {
      setBusy("");
    }
  }

  return (
    <>
      <div onClick={onClose} className="fixed inset-0 z-30 bg-black/60" />
      <aside className="fixed inset-y-0 right-0 z-40 flex w-full max-w-xl flex-col border-l border-white/10 bg-[#0d111d]">
        <div className="flex items-center justify-between border-b border-white/10 p-4">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold">
              <SourceDot demo /> Demo jobs
            </h2>
            <p className="mt-0.5 text-xs text-gray-400">
              Sample jobs for showing the app. Yellow dot = demo, green dot = real job.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-gray-400 hover:bg-white/10"
            aria-label="Close demo jobs"
          >
            <X size={18} />
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2 border-b border-white/10 px-4 py-3">
          <button
            type="button"
            onClick={() => run("seed")}
            disabled={Boolean(busy)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-yellow-500/90 px-3 py-1.5 text-xs font-medium text-black hover:bg-yellow-400 disabled:opacity-60"
          >
            {busy === "seed" && <Loader2 size={12} className="animate-spin" />}
            Load sample applications
          </button>
          <button
            type="button"
            onClick={onOpenApplications}
            className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-gray-200 hover:bg-white/5"
          >
            Open Applications
          </button>
          <button
            type="button"
            onClick={() => run("clear")}
            disabled={Boolean(busy)}
            className="ml-auto rounded-lg px-3 py-1.5 text-xs text-gray-400 hover:bg-white/5 hover:text-red-300"
          >
            Clear demo data
          </button>
          {message && <p className="w-full text-xs text-gray-300">{message}</p>}
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {loading && <p className="text-sm text-gray-400">Loading...</p>}
          {jobs.map((job) => (
            <JobCard key={job.id} rec={{ job, fit_score: null, match_score: 0 }} resumeId={resumeId} />
          ))}
        </div>
      </aside>
    </>
  );
}
