import { useEffect, useState } from "react";
import { ExternalLink, X } from "lucide-react";
import { extractApiError, listApplications, updateApplication } from "../api/veyroApi";

const STATUSES = ["saved", "applied", "interview", "offer", "rejected"];

/** Side drawer listing the jobs saved or applied to from the chat's job cards. */
// Mounted only while open, so it loads fresh data each time it opens.
export default function ApplicationsDrawer({ onClose }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [openLetter, setOpenLetter] = useState(null);

  useEffect(() => {
    let active = true;
    listApplications()
      .then((data) => active && setItems(data || []))
      .catch((err) => active && setError(extractApiError(err, "Could not load applications.")))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, []);

  async function changeStatus(id, status) {
    try {
      const updated = await updateApplication(id, { status });
      setItems((prev) => prev.map((a) => (a.id === id ? updated : a)));
    } catch (err) {
      setError(extractApiError(err, "Could not update the status."));
    }
  }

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

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {loading && <p className="text-sm text-gray-400">Loading...</p>}
          {error && <p className="text-sm text-red-300">{error}</p>}
          {!loading && !error && items.length === 0 && (
            <p className="text-sm text-gray-400">
              Nothing yet. Ask the agent to find jobs, then press Apply on a job card.
            </p>
          )}
          {items.map((app) => (
            <div key={app.id} className="rounded-xl border border-white/10 bg-[#111827] p-3 text-sm">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="font-medium text-white">{app.title}</p>
                  <p className="text-xs text-gray-400">
                    {[app.company, app.location].filter(Boolean).join(" · ") || "Company not listed"}
                  </p>
                  <p className="text-[11px] text-gray-500">
                    Updated {String(app.updated_at).slice(0, 10)}
                  </p>
                </div>
                <select
                  value={app.status}
                  onChange={(e) => changeStatus(app.id, e.target.value)}
                  className="rounded-lg border border-white/10 bg-[#080b14] px-2 py-1 text-xs capitalize text-gray-200"
                >
                  {STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>
              <div className="mt-2 flex gap-3 text-xs">
                <a
                  href={app.source_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-blue-300 hover:underline"
                >
                  Open listing <ExternalLink size={11} />
                </a>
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
          ))}
        </div>
      </aside>
    </>
  );
}
