import { useEffect, useState } from "react";
import { Copy, LifeBuoy, Loader2, Mail, X } from "lucide-react";
import { extractApiError, getSupportInfo, sendSupportRequest } from "../api/veyroApi";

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
          ? `Sent to ${info.email}. We'll reply to your email address. A copy is in Messages.`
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

  const field =
    "mt-1 w-full rounded-lg border border-white/10 bg-[#080b14] px-3 py-2 text-sm text-gray-100 outline-none focus:border-blue-500";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
      <div
        className="flex max-h-[90vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#0d111d]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-white/10 p-4">
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <LifeBuoy size={18} className="text-blue-400" /> Contact & support
          </h2>
          <button type="button" onClick={onClose} className="rounded-lg p-1.5 text-gray-400 hover:bg-white/10" aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <div className="space-y-4 overflow-y-auto p-4">
          <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-sm">
            <p className="text-xs text-gray-400">Email us any time</p>
            {info?.email ? (
              <div className="mt-1 flex items-center gap-2">
                <a href={`mailto:${info.email}`} className="inline-flex items-center gap-1.5 font-medium text-blue-300 hover:underline">
                  <Mail size={14} /> {info.email}
                </a>
                <button
                  type="button"
                  onClick={() => navigator.clipboard?.writeText(info.email)}
                  className="text-gray-400 hover:text-gray-200"
                  aria-label="Copy email address"
                >
                  <Copy size={13} />
                </button>
              </div>
            ) : (
              <p className="mt-1 text-gray-400">{info ? "Not set up yet." : "Loading..."}</p>
            )}
            <p className="mt-1 text-xs text-gray-500">For technical problems, account help, and questions about applications.</p>
          </div>

          <form onSubmit={submit} className="space-y-3">
            <label className="block text-xs text-gray-400">
              What is it about?
              <select
                value={form.category}
                onChange={(e) => setForm((f) => ({ ...f, category: e.target.value }))}
                className={field}
              >
                {CATEGORIES.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-xs text-gray-400">
              Subject
              <input
                required
                minLength={3}
                maxLength={200}
                value={form.subject}
                onChange={(e) => setForm((f) => ({ ...f, subject: e.target.value }))}
                placeholder="e.g. The mic doesn't start"
                className={field}
              />
            </label>
            <label className="block text-xs text-gray-400">
              Message
              <textarea
                required
                minLength={10}
                maxLength={5000}
                rows={5}
                value={form.message}
                onChange={(e) => setForm((f) => ({ ...f, message: e.target.value }))}
                placeholder="Tell us what happened and what you expected."
                className={field}
              />
            </label>
            <button
              type="submit"
              disabled={sending || !info?.email}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-500 disabled:opacity-60"
            >
              {sending && <Loader2 size={14} className="animate-spin" />}
              Send message
            </button>
            {result && <p className="text-xs text-green-300">{result}</p>}
            {error && <p className="text-xs text-red-300">{error}</p>}
          </form>
        </div>
      </div>
    </div>
  );
}
