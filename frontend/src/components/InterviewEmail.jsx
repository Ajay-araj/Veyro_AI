import { useState } from "react";
import { CalendarClock, MapPin, Send, UserRound, Video } from "lucide-react";
import { extractApiError, recordSentMessage } from "../api/veyroApi";
import { gmailComposeUrl } from "../mail/gmail";

const ICON = { size: 16, strokeWidth: 1.5 };

function formatInterviewTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

/** Date, place (or online) and interviewer of an arranged interview. */
export function InterviewDetails({ app }) {
  if (!app?.interview_at) return null;
  const online = app.interview_mode === "online";
  return (
    <div className="flex flex-col gap-1.5 rounded-control border border-hairline bg-accepted-surface p-3 text-small text-on-accepted">
      <p className="font-semibold">Interview arranged</p>
      <p className="flex gap-2">
        <CalendarClock {...ICON} className="mt-0.5 shrink-0" />
        <span className="font-mono">{formatInterviewTime(app.interview_at)} IST</span>
      </p>
      <p className="flex gap-2">
        {online ? <Video {...ICON} className="mt-0.5 shrink-0" /> : <MapPin {...ICON} className="mt-0.5 shrink-0" />}
        {app.interview_place}
      </p>
      {app.interviewer_name && (
        <p className="flex gap-2">
          <UserRound {...ICON} className="mt-0.5 shrink-0" />
          <span>
            {app.interviewer_name}
            {app.interviewer_email && <span className="font-mono"> · {app.interviewer_email}</span>}
          </span>
        </p>
      )}
    </div>
  );
}

/**
 * Write to the interviewer: the text opens in Gmail (from the user's own
 * account) and a copy is kept in Messages.
 */
export function EmailInterviewer({ app, onSent }) {
  const firstName = (app.interviewer_name || "").split(",")[0] || "Sir/Madam";
  const [open, setOpen] = useState(false);
  const [subject, setSubject] = useState(`Interview confirmation: ${app.title}`);
  const [body, setBody] = useState(
    `Dear ${firstName},\n\nThank you for selecting me for an interview for the ${app.title} role at ` +
      `${app.company || "your company"}. I confirm that I will attend on ` +
      `${formatInterviewTime(app.interview_at)} IST` +
      (app.interview_mode === "online" ? " (online)." : ` at ${app.interview_place}.`) +
      "\n\nPlease let me know if I should bring anything.\n\nThank you,\n"
  );
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  if (!app.interviewer_email) return null;

  async function send() {
    setError("");
    window.open(gmailComposeUrl({ to: app.interviewer_email, subject, body }), "_blank", "noopener");
    try {
      await recordSentMessage({
        application_id: app.id,
        recipient_email: app.interviewer_email,
        subject,
        body,
        is_demo: Boolean(app.is_demo),
      });
      setDone(true);
      setOpen(false);
      onSent?.();
    } catch (err) {
      setError(extractApiError(err, "Opened in Gmail, but couldn't keep a copy in Messages."));
    }
  }

  if (!open) {
    return (
      <div className="flex flex-col gap-1">
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="inline-flex w-fit items-center gap-1.5 rounded-control border border-primary bg-primary px-3 py-1.5 text-small font-medium text-white hover:bg-primary-hover"
        >
          <Send {...ICON} /> Email the interviewer
        </button>
        {done && <p className="text-small text-on-accepted">Opened in Gmail. A copy is in Messages.</p>}
      </div>
    );
  }
  const field =
    "w-full rounded-control border border-hairline bg-surface px-2 py-1.5 text-small outline-none focus:border-primary";
  return (
    <div className="flex flex-col gap-2 rounded-control border border-hairline bg-surface p-3">
      <p className="text-label text-ink-secondary">
        To <span className="font-mono text-ink">{app.interviewer_email}</span>
      </p>
      <label className="flex flex-col gap-1">
        <span className="text-label font-medium text-ink-secondary">Subject</span>
        <input value={subject} onChange={(e) => setSubject(e.target.value)} className={field} />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-label font-medium text-ink-secondary">Message</span>
        <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={7} className={field} />
      </label>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={send}
          className="inline-flex items-center gap-1.5 rounded-control border border-primary bg-primary px-3 py-1.5 text-small font-medium text-white hover:bg-primary-hover"
        >
          <Send {...ICON} /> Open in Gmail
        </button>
        <button
          type="button"
          onClick={() => setOpen(false)}
          className="rounded-control px-2 py-1.5 text-small font-medium text-ink-secondary hover:text-ink"
        >
          Cancel
        </button>
      </div>
      {error && <p className="text-small text-rejected">{error}</p>}
    </div>
  );
}
