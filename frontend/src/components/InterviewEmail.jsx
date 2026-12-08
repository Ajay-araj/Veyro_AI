import { useState } from "react";
import { CalendarClock, MapPin, Send, UserRound, Video } from "lucide-react";
import { extractApiError, recordSentMessage } from "../api/veyroApi";
import { gmailComposeUrl } from "../mail/gmail";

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
    <div className="mt-2 space-y-1 rounded-lg border border-green-500/30 bg-green-500/10 p-2.5 text-xs text-green-100">
      <p className="font-semibold text-green-300">Interview arranged</p>
      <p className="flex gap-1.5">
        <CalendarClock size={13} className="mt-0.5 shrink-0" /> {formatInterviewTime(app.interview_at)} IST
      </p>
      <p className="flex gap-1.5">
        {online ? <Video size={13} className="mt-0.5 shrink-0" /> : <MapPin size={13} className="mt-0.5 shrink-0" />}
        {app.interview_place}
      </p>
      {app.interviewer_name && (
        <p className="flex gap-1.5">
          <UserRound size={13} className="mt-0.5 shrink-0" /> {app.interviewer_name}
          {app.interviewer_email ? ` · ${app.interviewer_email}` : ""}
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
      <div className="mt-2">
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500"
        >
          <Send size={12} /> Email the interviewer
        </button>
        {done && <p className="mt-1 text-xs text-green-300">Opened in Gmail. A copy is in Messages.</p>}
      </div>
    );
  }
  const field =
    "w-full rounded-lg border border-white/10 bg-[#080b14] px-2 py-1.5 text-xs text-gray-100 outline-none focus:border-blue-500";
  return (
    <div className="mt-2 space-y-1.5 rounded-lg border border-white/10 p-2">
      <p className="text-[11px] text-gray-400">To: {app.interviewer_email}</p>
      <input value={subject} onChange={(e) => setSubject(e.target.value)} className={field} />
      <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={7} className={field} />
      <div className="flex gap-2">
        <button
          type="button"
          onClick={send}
          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500"
        >
          <Send size={12} /> Open in Gmail
        </button>
        <button type="button" onClick={() => setOpen(false)} className="text-xs text-gray-400 hover:text-gray-200">
          Cancel
        </button>
      </div>
      {error && <p className="text-xs text-red-300">{error}</p>}
    </div>
  );
}
