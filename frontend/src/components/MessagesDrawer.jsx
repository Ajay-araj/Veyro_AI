import { useEffect, useState } from "react";
import { ArrowDownLeft, ArrowUpRight, Mail, X } from "lucide-react";
import { extractApiError, listApplications, listMessages, markMessageRead } from "../api/veyroApi";
import { EmailInterviewer, InterviewDetails } from "./InterviewEmail";
import { SourceDot } from "./JobCard";

const KIND_LABEL = {
  interview: "Interview invite",
  reply: "Company reply",
  support: "Support",
  sent: "Sent by you",
};

/** Messages: company replies, interview invites, support, and what the user sent. */
export default function MessagesDrawer({ onClose, onChanged }) {
  const [messages, setMessages] = useState([]);
  const [apps, setApps] = useState({});
  const [openId, setOpenId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let active = true;
    const load = () =>
      Promise.all([listMessages(), listApplications()])
        .then(([msgs, applications]) => {
          if (!active) return;
          setMessages(msgs || []);
          setApps(Object.fromEntries((applications || []).map((a) => [a.id, a])));
        })
        .catch((err) => active && setError(extractApiError(err, "Could not load messages.")))
        .finally(() => active && setLoading(false));
    load();
    const timer = setInterval(load, 8000); // a demo reply may arrive while this is open
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [reload]);

  async function open(msg) {
    setOpenId(openId === msg.id ? null : msg.id);
    if (!msg.is_read) {
      try {
        const updated = await markMessageRead(msg.id);
        setMessages((prev) => prev.map((m) => (m.id === msg.id ? updated : m)));
        onChanged?.();
      } catch {
        // stays unread; harmless
      }
    }
  }

  return (
    <>
      <div onClick={onClose} className="fixed inset-0 z-30 bg-black/60" />
      <aside className="fixed inset-y-0 right-0 z-40 flex w-full max-w-lg flex-col border-l border-white/10 bg-[#0d111d]">
        <div className="flex items-center justify-between border-b border-white/10 p-4">
          <div>
            <h2 className="text-base font-semibold">Messages</h2>
            <p className="text-xs text-gray-400">Replies from companies, interview invites and support.</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-gray-400 hover:bg-white/10"
            aria-label="Close messages"
          >
            <X size={18} />
          </button>
        </div>

        <div className="flex-1 space-y-2 overflow-y-auto p-4">
          {loading && <p className="text-sm text-gray-400">Loading...</p>}
          {error && <p className="text-sm text-red-300">{error}</p>}
          {!loading && !error && messages.length === 0 && (
            <p className="text-sm text-gray-400">
              No messages yet. Apply to a demo job by email and the company's reply arrives here.
            </p>
          )}
          {messages.map((msg) => {
            const app = msg.application_id ? apps[msg.application_id] : null;
            const isOpen = openId === msg.id;
            const unread = msg.direction === "in" && !msg.is_read;
            return (
              <div
                key={msg.id}
                className={`rounded-xl border p-3 text-sm ${
                  unread ? "border-blue-500/40 bg-blue-500/5" : "border-white/10 bg-[#111827]"
                }`}
              >
                <button type="button" onClick={() => open(msg)} className="w-full text-left">
                  <div className="flex items-center gap-2 text-[11px] text-gray-400">
                    {msg.direction === "in" ? <ArrowDownLeft size={12} /> : <ArrowUpRight size={12} />}
                    <span className="truncate">
                      {msg.direction === "in" ? msg.sender_name || msg.sender_email : `To ${msg.recipient_email}`}
                    </span>
                    {msg.kind !== "support" && <SourceDot demo={msg.is_demo} />}
                    <span className="ml-auto shrink-0">{new Date(msg.created_at).toLocaleString("en-IN")}</span>
                  </div>
                  <p className={`mt-1 ${unread ? "font-semibold text-white" : "text-gray-200"}`}>{msg.subject}</p>
                  <p className="text-[11px] text-gray-500">
                    {KIND_LABEL[msg.kind] || msg.kind}
                    {msg.emailed ? " · also sent by email" : ""}
                  </p>
                </button>
                {isOpen && (
                  <div className="mt-2 border-t border-white/10 pt-2">
                    <p className="whitespace-pre-wrap text-xs leading-relaxed text-gray-200">{msg.body}</p>
                    {msg.kind === "interview" && app && (
                      <>
                        <InterviewDetails app={app} />
                        <EmailInterviewer app={app} onSent={() => setReload((n) => n + 1)} />
                      </>
                    )}
                    {msg.direction === "in" && msg.sender_email && msg.kind !== "interview" && (
                      <a
                        href={`mailto:${msg.sender_email}`}
                        className="mt-2 inline-flex items-center gap-1 text-xs text-blue-300 hover:underline"
                      >
                        <Mail size={12} /> Reply by email
                      </a>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </aside>
    </>
  );
}
