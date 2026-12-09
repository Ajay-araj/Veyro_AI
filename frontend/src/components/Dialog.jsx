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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/20 p-4" onClick={onClose}>
      <div
        role="dialog"
        aria-label={title}
        className={`flex max-h-[90vh] w-full ${width} flex-col overflow-hidden rounded-card border border-hairline bg-surface shadow-float`}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-center justify-between border-b border-hairline px-5 py-3">
          <h2 className="flex items-center gap-2 text-lg font-semibold">
            {titleIcon}
            {title}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-7 w-7 items-center justify-center rounded-control text-ink-secondary hover:bg-surface-subtle hover:text-ink"
            aria-label={`Close ${title}`}
          >
            <X size={16} strokeWidth={1.5} />
          </button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
        {footer && <footer className="flex items-center justify-end gap-3 border-t border-hairline px-5 py-3">{footer}</footer>}
      </div>
    </div>
  );
}

export const FIELD =
  "w-full rounded-control border border-hairline bg-surface px-3 py-2 text-body outline-none transition-colors duration-150 focus:border-primary";
export const LABEL = "flex flex-col gap-1 text-label font-medium text-ink-secondary";
export const BUTTON_PRIMARY =
  "inline-flex items-center gap-1.5 rounded-control border border-primary bg-primary px-4 py-1.5 text-small font-medium text-white transition-colors duration-150 hover:bg-primary-hover disabled:opacity-50";
export const BUTTON_SECONDARY =
  "inline-flex items-center gap-1.5 rounded-control border border-hairline bg-surface px-4 py-1.5 text-small font-medium transition-colors duration-150 hover:bg-surface-subtle disabled:opacity-50";
