import { useEffect, useState } from "react";
import { Check, Copy, Loader2, Mail } from "lucide-react";
import { extractApiError, getSupportInfo, sendSupportRequest } from "../api/veyroApi";
import Dialog, { BUTTON_PRIMARY, FIELD, LABEL } from "./Dialog";

const CATEGORIES = [
  { id: "technical", label: "Technical problem" },
  { id: "customer_service", label: "Customer service" },
  { id: "feedback", label: "Feedback or suggestion" },
];

/** Contact details, and a form that emails Veyro's support inbox. */
export default function SupportModal({ onClose, onSent }) {
  const [info, setInfo] = useState(null);
  const [form, setForm] = useState({ category: "technical", subject: "", message: "" });
  const [sending, setSending] = useState(false);
  const [result, setResult] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    getSupportInfo()
      .then(setInfo)
      .catch(() => setInfo({ email: null, can_send: false }));
  }, []);

  async function submit(event) {
    event.preventDefault();
    setError("");
    setResult("");
    setSending(true);
    try {
      await sendSupportRequest(form);
      setResult(
        info?.can_send
          ? `Sent. We'll reply to your email address. A copy is in Messages.`
          : `Saved in Messages. Email sending isn't set up yet, so please also write to ${info?.email || "us"}.`
      );
      setForm((f) => ({ ...f, subject: "", message: "" }));
      onSent?.();
    } catch (err) {
      setError(extractApiError(err, "Couldn't send your message."));
    } finally {
      setSending(false);
    }
  }

  const [copied, setCopied] = useState(false);

  return (
    <Dialog title="Contact & support" onClose={onClose} width="max-w-[520px]">
      <div className="flex flex-col gap-5 p-5">
        <div className="flex flex-col gap-1 rounded-control border border-hairline bg-paper p-3">
          <p className="text-label font-medium text-ink-secondary">Email us any time</p>
          {info?.email ? (
            <div className="flex items-center gap-2">
              <a href={`mailto:${info.email}`} className="inline-flex items-center gap-1.5 font-mono text-small font-medium text-primary hover:underline">
                <Mail size={16} strokeWidth={1.5} /> {info.email}
              </a>
              <button
                type="button"
                onClick={() => {
                  navigator.clipboard?.writeText(info.email);
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1500);
                }}
                className="rounded-control p-1 text-ink-secondary hover:bg-surface-subtle hover:text-ink"
                aria-label="Copy email address"
              >
                {copied ? <Check size={14} strokeWidth={1.5} /> : <Copy size={14} strokeWidth={1.5} />}
              </button>
            </div>
          ) : (
            <p className="text-small text-ink-secondary">{info ? "Not set up yet." : "Loading…"}</p>
          )}
          <p className="text-small text-ink-secondary">For technical problems, account help and questions about applications.</p>
        </div>

        <form onSubmit={submit} className="flex flex-col gap-4">
          <label className={LABEL}>
            What is it about?
            <select value={form.category} onChange={(e) => setForm((f) => ({ ...f, category: e.target.value }))} className={FIELD}>
              {CATEGORIES.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label}
                </option>
              ))}
            </select>
          </label>
          <label className={LABEL}>
            Subject
            <input
              required
              minLength={3}
              maxLength={200}
              value={form.subject}
              onChange={(e) => setForm((f) => ({ ...f, subject: e.target.value }))}
              placeholder="The mic doesn't start"
              className={FIELD}
            />
          </label>
          <label className={LABEL}>
            Message
            <textarea
              required
              minLength={10}
              maxLength={5000}
              rows={5}
              value={form.message}
              onChange={(e) => setForm((f) => ({ ...f, message: e.target.value }))}
              placeholder="What happened, and what did you expect?"
              className={FIELD}
            />
          </label>
          <div className="flex flex-col gap-2">
            <button type="submit" disabled={sending || !info?.email} className={`${BUTTON_PRIMARY} w-fit`}>
              {sending && <Loader2 size={14} strokeWidth={1.5} className="animate-spin" />}
              Send message
            </button>
            {result && <p className="text-small text-on-accepted">{result}</p>}
            {error && <p className="text-small text-rejected">{error}</p>}
          </div>
        </form>
      </div>
    </Dialog>
  );
}
