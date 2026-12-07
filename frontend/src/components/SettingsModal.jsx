import { useEffect, useState } from "react";
import { CheckCircle2, CircleAlert, Trash2, X } from "lucide-react";
import { deleteResume, extractApiError, getSettingsStatus, saveProfile } from "../api/veyroApi";

const KEY_HELP = {
  "JSearch (LinkedIn, Naukri, Indeed...)": "JSEARCH_API_KEY: subscribe to JSearch on rapidapi.com (free tier) and copy your RapidAPI key.",
  Jooble: "JOOBLE_API_KEY: request a free key at jooble.org/api/about.",
  Adzuna: "ADZUNA_APP_ID and ADZUNA_APP_KEY: free at developer.adzuna.com.",
};

function StatusRow({ ok, name, detail }) {
  return (
    <div className="flex items-start gap-2.5 py-1.5">
      {ok ? (
        <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-green-400" />
      ) : (
        <CircleAlert size={16} className="mt-0.5 shrink-0 text-yellow-400" />
      )}
      <div>
        <p className="text-sm text-gray-100">{name}</p>
        {detail && <p className="text-xs text-gray-400">{detail}</p>}
      </div>
    </div>
  );
}

/** Profile, resumes, and which services are connected. Mounted only while open. */
export default function SettingsModal({ profile, resumes, onClose, onProfileSaved, onResumesChanged }) {
  const [form, setForm] = useState(() => ({
    name: profile?.name || "",
    target_role: profile?.target_role || "",
    location: profile?.location || "",
    work_mode: profile?.work_mode || "",
    experience_level: profile?.experience_level || "",
    expected_monthly_salary: profile?.expected_monthly_salary ?? "",
    default_resume_id: profile?.default_resume_id ?? "",
  }));
  const [status, setStatus] = useState(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    let active = true;
    getSettingsStatus()
      .then((data) => active && setStatus(data))
      .catch(() => active && setStatus({ error: true }));
    return () => {
      active = false;
    };
  }, []);

  function field(key) {
    return { value: form[key], onChange: (e) => setForm((f) => ({ ...f, [key]: e.target.value })) };
  }

  async function handleSave() {
    setSaving(true);
    setMessage("");
    try {
      const saved = await saveProfile({
        ...form,
        expected_monthly_salary: form.expected_monthly_salary === "" ? null : Number(form.expected_monthly_salary),
        default_resume_id: form.default_resume_id === "" ? null : Number(form.default_resume_id),
      });
      onProfileSaved(saved);
      setMessage("Saved.");
    } catch (err) {
      setMessage(extractApiError(err, "Couldn't save your profile."));
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteResume(id) {
    if (!window.confirm("Delete this resume from Veyro? This can't be undone.")) return;
    try {
      await deleteResume(id);
      await onResumesChanged();
    } catch (err) {
      setMessage(extractApiError(err, "Couldn't delete the resume."));
    }
  }

  const input =
    "mt-1 w-full rounded-lg border border-white/10 bg-[#080b14] px-3 py-2 text-sm text-gray-100 outline-none focus:border-blue-500";
  const ai = status?.ai;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#0d111d]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-white/10 px-5 py-3">
          <h2 className="text-base font-semibold">Settings</h2>
          <button type="button" onClick={onClose} className="rounded-lg p-1.5 text-gray-400 hover:bg-white/10" aria-label="Close settings">
            <X size={18} />
          </button>
        </div>

        <div className="space-y-6 overflow-y-auto px-5 py-4">
          <section>
            <h3 className="text-sm font-semibold text-white">Your job search</h3>
            <p className="text-xs text-gray-400">
              Veyro uses these whenever you ask for jobs without saying otherwise.
            </p>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              <label className="text-xs text-gray-400">
                Your name
                <input className={input} {...field("name")} placeholder="e.g. Priya" />
              </label>
              <label className="text-xs text-gray-400">
                Role you want
                <input className={input} {...field("target_role")} placeholder="e.g. Python developer" />
              </label>
              <label className="text-xs text-gray-400">
                Location
                <input className={input} {...field("location")} placeholder="e.g. Bangalore" />
              </label>
              <label className="text-xs text-gray-400">
                Expected salary per month (₹)
                <input className={input} type="number" min="0" step="1000" {...field("expected_monthly_salary")} placeholder="e.g. 40000" />
              </label>
              <label className="text-xs text-gray-400">
                Experience level
                <select className={input} {...field("experience_level")}>
                  <option value="">Any</option>
                  <option value="internship">Internship</option>
                  <option value="fresher">Fresher (0-1 years)</option>
                  <option value="junior">Junior (1-3 years)</option>
                  <option value="mid">Mid (3-6 years)</option>
                  <option value="senior">Senior (6+ years)</option>
                </select>
              </label>
              <label className="text-xs text-gray-400">
                Work mode
                <select className={input} {...field("work_mode")}>
                  <option value="">Any</option>
                  <option value="remote">Remote</option>
                  <option value="hybrid">Hybrid</option>
                  <option value="onsite">On-site</option>
                </select>
              </label>
            </div>
          </section>

          <section>
            <h3 className="text-sm font-semibold text-white">Resumes</h3>
            <p className="text-xs text-gray-400">Attach a new one with the paperclip in the message box.</p>
            {resumes.length === 0 ? (
              <p className="mt-2 text-sm text-gray-400">No resume yet.</p>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {resumes.map((r) => (
                  <li key={r.id} className="flex items-center justify-between gap-3 rounded-lg bg-white/5 px-3 py-2 text-sm">
                    <label className="flex min-w-0 items-center gap-2">
                      <input
                        type="radio"
                        name="default-resume"
                        checked={String(form.default_resume_id || resumes[0].id) === String(r.id)}
                        onChange={() => setForm((f) => ({ ...f, default_resume_id: r.id }))}
                      />
                      <span className="truncate">{r.filename}</span>
                    </label>
                    <button type="button" onClick={() => handleDeleteResume(r.id)} className="text-gray-400 hover:text-red-300" aria-label={`Delete ${r.filename}`}>
                      <Trash2 size={15} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section>
            <h3 className="text-sm font-semibold text-white">Connections</h3>
            <p className="text-xs text-gray-400">
              Keys go in <code className="rounded bg-white/10 px-1">backend/.env</code>. Job feed
              and voice keys work as soon as the file is saved; AI keys need a backend restart.
            </p>
            {!status && <p className="mt-2 text-sm text-gray-400">Checking...</p>}
            {status?.error && <p className="mt-2 text-sm text-red-300">Couldn't reach the backend.</p>}
            {status && !status.error && (
              <div className="mt-2 divide-y divide-white/5">
                {ai?.providers &&
                  Object.entries(ai.providers).map(([name, info]) => (
                    <StatusRow
                      key={name}
                      ok={info.configured}
                      name={`AI: ${name}${name === ai.primary_provider ? " (main)" : ""}`}
                      detail={info.configured ? info.model : `Add ${name.toUpperCase()}_API_KEY, then restart the backend.`}
                    />
                  ))}
                {status.job_feeds?.map((feed) => (
                  <StatusRow
                    key={feed.name}
                    ok={feed.status === "ok"}
                    name={`Jobs: ${feed.name}`}
                    detail={feed.status === "ok" ? null : KEY_HELP[feed.name] || feed.message}
                  />
                ))}
                <StatusRow
                  ok={status.voice?.configured}
                  name="Voice and languages: Sarvam AI"
                  detail={status.voice?.configured ? null : "SARVAM_API_KEY: get one at dashboard.sarvam.ai."}
                />
              </div>
            )}
          </section>
        </div>

        <div className="flex items-center justify-end gap-3 border-t border-white/10 px-5 py-3">
          {message && <span className="text-xs text-gray-300">{message}</span>}
          <button type="button" onClick={onClose} className="rounded-lg px-3 py-1.5 text-sm text-gray-300 hover:bg-white/5">
            Close
          </button>
          <button
            type="button"
            onClick={handleSave}
            disabled={saving}
            className="rounded-lg bg-blue-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-blue-500 disabled:opacity-60"
          >
            {saving ? "Saving..." : "Save"}
          </button>
        </div>
      </div>
    </div>
  );
}
