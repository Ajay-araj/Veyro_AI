import { useEffect } from "react";
import { X } from "lucide-react";

/** A centred dialog over the workspace. Esc or a click outside closes it. */
export default function Dialog({ title, titleIcon, onClose, footer, children, width = "max-w-[720px]" }) {
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose?.();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-[2px]" onClick={onClose}>
      <div
        role="dialog"
        aria-label={title}
        className={`flex max-h-[90vh] w-full ${width} flex-col overflow-hidden rounded-[18px] border border-[#24252b] bg-[#111215] bg-[radial-gradient(90%_60%_at_0%_0%,rgba(59,130,246,0.12),transparent_60%)] shadow-[inset_0_1px_0_rgba(255,255,255,0.05),0_24px_70px_rgba(0,0,0,0.6),0_0_40px_rgba(37,99,235,0.08)]`}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-center justify-between px-6 pb-2 pt-5">
          <h2 className="flex items-center gap-2 text-[19px] font-semibold tracking-[-0.01em] text-white">
            {titleIcon}
            {title}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-8 w-8 items-center justify-center rounded-[10px] text-[#8e919b] transition-colors duration-150 hover:bg-white/5 hover:text-white"
            aria-label={`Close ${title}`}
          >
            <X size={16} strokeWidth={1.5} />
          </button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
        {footer && <footer className="flex items-center justify-end gap-3 px-6 pb-5 pt-3">{footer}</footer>}
      </div>
    </div>
  );
}

export const FIELD =
  "w-full rounded-[10px] border border-[#26272e] bg-[#0d0e11] px-3 py-2.5 text-body text-white outline-none transition-colors duration-150 placeholder:text-[#5f626c] focus:border-[#3b82f6] focus:shadow-[0_0_0_3px_rgba(59,130,246,0.15)]";
export const LABEL = "flex flex-col gap-1 text-label font-medium text-ink-secondary";
export const BUTTON_PRIMARY =
  "inline-flex items-center gap-1.5 rounded-[10px] bg-primary px-4 py-2 text-small font-semibold text-white shadow-[0_0_16px_rgba(37,99,235,0.3)] transition-colors duration-150 hover:bg-primary-hover disabled:opacity-50";
export const BUTTON_SECONDARY =
  "inline-flex items-center gap-1.5 rounded-[10px] border border-[#26272e] bg-[#16171b] px-4 py-2 text-small font-medium text-[#d9dbe1] transition-colors duration-150 hover:bg-[#1d1e23] hover:text-white disabled:opacity-50";
