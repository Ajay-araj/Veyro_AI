import { useEffect, useState } from "react";
import { CircleAlert, CircleCheck, FileText, Plug, Trash2, UserRound } from "lucide-react";
import { deleteResume, extractApiError, getSettingsStatus, saveProfile } from "../api/veyroApi";
import { authEnabled, connectGmail, forgetGmailToken, getGmailToken, signOut } from "../auth/supabase";
import Dialog, { BUTTON_PRIMARY, BUTTON_SECONDARY, FIELD, LABEL } from "./Dialog";
import ShapeGlyph from "./ShapeGlyph";

const KEY_HELP = {
  "JSearch (LinkedIn, Naukri, Indeed...)": "JSEARCH_API_KEY: subscribe to JSearch on rapidapi.com (free tier) and copy your key.",
  Jooble: "JOOBLE_API_KEY: request a free key at jooble.org/api/about.",
  Adzuna: "ADZUNA_APP_ID and ADZUNA_APP_KEY: free at developer.adzuna.com.",
  Careerjet: "CAREERJET_API_KEY from your Careerjet publisher account; also add this server's IP address there.",
  "Jobspipe (LinkedIn, Indeed)": "JOBSPIPE_API_KEY: sign up at jobspipe.dev/signup (1,000 free job credits).",
};

const TABS = [
  { id: "profile", label: "Profile", icon: UserRound },
  { id: "resumes", label: "Resumes", icon: FileText },
  { id: "connections", label: "Connections", icon: Plug },
];

function StatusRow({ ok, name, detail, action }) {
  const Icon = ok ? CircleCheck : CircleAlert;
  return (
    <li className="flex items-start justify-between gap-3 border-b border-hairline py-3">
      <span className="flex items-start gap-2">
        <Icon size={16} strokeWidth={1.5} className={`mt-0.5 shrink-0 ${ok ? "text-accepted" : "text-waiting"}`} />
        <span className="flex flex-col">
          <span className="text-small font-medium">{name}</span>
          {detail && <span className="text-small text-ink-secondary">{detail}</span>}
        </span>
      </span>
      {action}
    </li>
  );
}

/** Profile, resumes, and which services are connected. Mounted only while open. */
export default function SettingsModal({ profile, resumes, onClose, onProfileSaved, onResumesChanged }) {
  const [tab, setTab] = useState("profile");
  const [logoutHover, setLogoutHover] = useState(false);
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
  // Asked in the page itself: the browser's confirm() popup can be blocked.
  const [confirmDelete, setConfirmDelete] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const [gmailConnected, setGmailConnected] = useState(() => Boolean(getGmailToken()));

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
    setDeleting(true);
    try {
      await deleteResume(id);
      if (String(form.default_resume_id) === String(id)) {
        setForm((f) => ({ ...f, default_resume_id: "" }));
      }
      setConfirmDelete(null);
      await onResumesChanged();
    } catch (err) {
      setMessage(extractApiError(err, "Couldn't delete the resume."));
    } finally {
      setDeleting(false);
    }
  }

  const ai = status?.ai;

  return (
    <Dialog
      title="Settings"
      onClose={onClose}
      footer={
        <>
          {authEnabled && (
            <button
              type="button"
              onClick={() => signOut()}
              onMouseEnter={() => setLogoutHover(true)}
              onMouseLeave={() => setLogoutHover(false)}
              className="mr-auto inline-flex items-center gap-2 rounded-[10px] border border-[#26272e] bg-[#16171b] px-3 py-2 text-small font-medium text-[#c9cbd2] transition-colors duration-150 hover:border-[#5a2328] hover:bg-[#2c1416] hover:text-rejected"
            >
              <ShapeGlyph shape="logout" size={16} idle active={logoutHover} /> Log out
            </button>
          )}
          {message && <span className={`${authEnabled ? "" : "mr-auto "}text-small text-ink-secondary`}>{message}</span>}
          <button type="button" onClick={onClose} className={BUTTON_SECONDARY}>
            Close
          </button>
          {tab !== "connections" && (
            <button type="button" onClick={handleSave} disabled={saving} className={BUTTON_PRIMARY}>
              {saving ? "Saving…" : "Save changes"}
            </button>
          )}
        </>
      }
    >
      <div className="flex min-h-[420px] flex-col sm:flex-row">
        <nav aria-label="Settings sections" className="flex shrink-0 gap-1 px-4 pb-2 pt-3 sm:w-48 sm:flex-col sm:pb-4">
          {TABS.map((t) => {
            const Icon = t.icon;
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                aria-current={active ? "page" : undefined}
                className={`relative flex items-center gap-2.5 rounded-[10px] px-3 py-2 text-left text-[14px] font-medium transition-colors duration-150 ${
                  active
                    ? "bg-gradient-to-r from-[#16233d] to-[#121316] text-white"
                    : "text-[#9b9ea8] hover:bg-white/[0.03] hover:text-white"
                }`}
              >
                {active && (
                  <span className="absolute inset-y-2 left-0 w-[3px] rounded-full bg-[#3b82f6] shadow-[0_0_8px_rgba(59,130,246,0.8)]" />
                )}
                <Icon size={16} strokeWidth={1.75} className={active ? "text-[#7fb0ff]" : ""} />
                {t.label}
              </button>
            );
          })}
        </nav>

        <div className="min-w-0 flex-1 px-6 pb-4 pt-3">
          {tab === "profile" && (
            <section className="flex flex-col gap-4">
              <p className="text-small text-ink-secondary">Veyro uses these whenever you ask for jobs without saying otherwise.</p>
              <div className="grid gap-4 sm:grid-cols-2">
                <label className={LABEL}>
                  Name
                  <input className={FIELD} {...field("name")} placeholder="Ananya Iyer" />
                </label>
                <label className={LABEL}>
                  Target role
                  <input className={FIELD} {...field("target_role")} placeholder="Customer support executive" />
                </label>
                <label className={LABEL}>
                  Preferred location
                  <input className={FIELD} {...field("location")} placeholder="Kochi" />
                </label>
                <label className={LABEL}>
                  Expected salary (₹ per month)
                  <input
                    className={`${FIELD} font-mono`}
                    type="number"
                    min="0"
                    step="1000"
                    {...field("expected_monthly_salary")}
                    placeholder="25000"
                  />
                </label>
                <label className={LABEL}>
                  Work mode
                  <select className={FIELD} {...field("work_mode")}>
                    <option value="">Any</option>
                    <option value="onsite">On-site</option>
                    <option value="hybrid">Hybrid</option>
                    <option value="remote">Remote</option>
                  </select>
                </label>
                <label className={LABEL}>
                  Experience level
                  <select className={FIELD} {...field("experience_level")}>
                    <option value="">Any</option>
                    <option value="internship">Student (internships)</option>
                    <option value="fresher">Fresher (0–1 years)</option>
                    <option value="junior">1–3 years</option>
                    <option value="mid">3–6 years</option>
                    <option value="senior">6+ years</option>
                  </select>
                </label>
              </div>
            </section>
          )}

          {tab === "resumes" && (
            <section className="flex flex-col gap-3">
              <p className="text-small text-ink-secondary">
                The default resume is used for scoring and applications. Attach a new one with "Attach resume" in the message box.
              </p>
              {resumes.length === 0 ? (
                <p className="text-small text-ink-secondary">No resume yet.</p>
              ) : (
                <ul className="flex flex-col border-t border-hairline">
                  {resumes.map((r) => (
                    <li key={r.id} className="flex items-center justify-between gap-3 border-b border-hairline py-3">
                      <label className="flex min-w-0 items-center gap-3">
                        <input
                          type="radio"
                          name="default-resume"
                          className="accent-primary"
                          checked={String(form.default_resume_id || resumes[0].id) === String(r.id)}
                          onChange={() => setForm((f) => ({ ...f, default_resume_id: r.id }))}
                        />
                        <span className="truncate font-mono text-small">{r.filename}</span>
                      </label>
                      {confirmDelete === r.id ? (
                        <span className="flex shrink-0 items-center gap-2 text-small">
                          <span className="text-ink-secondary">Delete?</span>
                          <button
                            type="button"
                            onClick={() => handleDeleteResume(r.id)}
                            disabled={deleting}
                            className="rounded-control bg-rejected px-2 py-1 text-label font-medium text-white disabled:opacity-60"
                          >
                            {deleting ? "Deleting…" : "Yes, delete"}
                          </button>
                          <button type="button" onClick={() => setConfirmDelete(null)} className="text-label text-ink-secondary hover:text-ink">
                            Cancel
                          </button>
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setConfirmDelete(r.id)}
                          className="rounded-control p-1 text-ink-secondary hover:text-rejected"
                          aria-label={`Delete ${r.filename}`}
                        >
                          <Trash2 size={16} strokeWidth={1.5} />
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {tab === "connections" && (
            <section className="flex flex-col gap-2">
              <p className="text-small text-ink-secondary">
                Keys go in <code className="rounded bg-surface-subtle px-1 font-mono">backend/.env</code>. Job feed and voice keys
                work as soon as the file is saved; AI keys need a backend restart.
              </p>
              {!status && <p className="text-small text-ink-secondary">Checking…</p>}
              {status?.error && <p className="text-small text-rejected">Couldn't reach the backend.</p>}
              <ul className="flex flex-col border-t border-hairline">
                {authEnabled && (
                  <StatusRow
                    ok={gmailConnected}
                    name="Gmail (apply by email)"
                    detail={
                      gmailConnected
                        ? "Connected in this tab. Apply by email opens a draft with your resume attached."
                        : "Lets Apply by email open a Gmail draft with your resume PDF attached. Nothing is sent until you press Send."
                    }
                    action={
                      gmailConnected ? (
                        <button
                          type="button"
                          onClick={() => {
                            forgetGmailToken();
                            setGmailConnected(false);
                          }}
                          className="shrink-0 text-small font-medium text-ink-secondary hover:text-rejected"
                        >
                          Disconnect
                        </button>
                      ) : (
                        <button type="button" onClick={() => connectGmail()} className={`${BUTTON_PRIMARY} shrink-0`}>
                          Connect Gmail
                        </button>
                      )
                    }
                  />
                )}
                {status &&
                  !status.error &&
                  ai?.providers &&
                  Object.entries(ai.providers).map(([name, info]) => (
                    <StatusRow
                      key={name}
                      ok={info.configured}
                      name={`AI: ${name.charAt(0).toUpperCase() + name.slice(1)}${name === ai.primary_provider ? " (main)" : " (backup)"}`}
                      detail={info.configured ? <span className="font-mono">{info.model}</span> : `Add ${name.toUpperCase()}_API_KEY, then restart the backend.`}
                    />
                  ))}
                {status && !status.error && (
                  <StatusRow
                    ok={status.voice?.configured}
                    name="Voice: Sarvam AI"
                    detail={status.voice?.configured ? null : "SARVAM_API_KEY: get one at dashboard.sarvam.ai."}
                  />
                )}
                {status?.job_feeds?.map((feed) => (
                  <StatusRow
                    key={feed.name}
                    ok={feed.status === "ok"}
                    name={`Jobs: ${feed.name}`}
                    detail={feed.status === "ok" ? null : KEY_HELP[feed.name] || feed.message}
                  />
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
    </Dialog>
  );
}
