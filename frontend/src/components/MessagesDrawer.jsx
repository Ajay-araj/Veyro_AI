import { useEffect, useState } from "react";
import { ArrowDownLeft, ArrowUpRight, Mail } from "lucide-react";
import { extractApiError, listApplications, listMessages, markMessageRead } from "../api/veyroApi";
import { EmailInterviewer, InterviewDetails } from "./InterviewEmail";
import { SourceDot } from "./JobCard";
import Sheet from "./Sheet";

const KIND_LABEL = {
  interview: "Interview invite",
  reply: "Company reply",
  support: "Support",
  sent: "Sent by you",
};

function when(text) {
  const date = new Date(text);
  const today = new Date().toDateString() === date.toDateString();
  return today
    ? date.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })
    : date.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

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
    <Sheet title="Messages" subtitle="Replies from companies, interview invites and support." onClose={onClose}>
      {loading && <p className="px-5 py-4 text-small text-ink-secondary">Loading…</p>}
      {error && <p className="px-5 py-4 text-small text-rejected">{error}</p>}
      {!loading && !error && messages.length === 0 && (
        <p className="px-5 py-6 text-small text-ink-secondary">
          No messages yet. Apply to a demo job by email and the company's reply arrives here.
        </p>
      )}
      <ul className="flex flex-col">
        {messages.map((msg) => {
          const app = msg.application_id ? apps[msg.application_id] : null;
          const isOpen = openId === msg.id;
          const unread = msg.direction === "in" && !msg.is_read;
          const Direction = msg.direction === "in" ? ArrowDownLeft : ArrowUpRight;
          return (
            <li
              key={msg.id}
              className={`border-b border-hairline bg-surface ${unread ? "border-l-2 border-l-primary" : "border-l-2 border-l-transparent"}`}
            >
              <button type="button" onClick={() => open(msg)} className="flex w-full flex-col gap-0.5 px-5 py-3 text-left hover:bg-surface-subtle" aria-expanded={isOpen}>
                <span className="flex items-center gap-2 text-small text-ink-secondary">
                  <Direction size={14} strokeWidth={1.5} className="shrink-0" />
                  <span className="truncate">
                    {msg.direction === "in" ? msg.sender_name || msg.sender_email : `To ${msg.recipient_email}`}
                  </span>
                  {msg.kind !== "support" && <SourceDot demo={msg.is_demo} />}
                  <span className="ml-auto shrink-0 font-mono text-label">{when(msg.created_at)}</span>
                </span>
                <span className={unread ? "font-semibold" : ""}>{msg.subject}</span>
                <span className="text-label text-ink-secondary">
                  {KIND_LABEL[msg.kind] || msg.kind}
                  {msg.emailed ? " · also sent by email" : ""}
                </span>
              </button>
              {isOpen && (
                <div className="flex flex-col gap-3 px-5 pb-4">
                  <p className="whitespace-pre-wrap border-t border-hairline pt-3 text-small">{msg.body}</p>
                  {msg.kind === "interview" && app && (
                    <>
                      <InterviewDetails app={app} />
                      <EmailInterviewer app={app} onSent={() => setReload((n) => n + 1)} />
                    </>
                  )}
                  {msg.direction === "in" && msg.sender_email && msg.kind !== "interview" && (
                    <a
                      href={`mailto:${msg.sender_email}`}
                      className="inline-flex w-fit items-center gap-1.5 text-small font-medium text-primary hover:underline"
                    >
                      <Mail size={14} strokeWidth={1.5} /> Reply by email
                    </a>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </Sheet>
  );
}
