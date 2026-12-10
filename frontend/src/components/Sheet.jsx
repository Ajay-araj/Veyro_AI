import { useEffect } from "react";
import { X } from "lucide-react";

/** A 480px panel that slides over the workspace from the right (full screen on phones). */
export default function Sheet({ title, subtitle, titleAdornment, onClose, toolbar, children, width = "sm:max-w-[480px]" }) {
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose?.();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <>
      <div onClick={onClose} className="fixed inset-0 z-30 bg-black/60" />
      <aside
        role="dialog"
        aria-label={title}
        className={`sheet-enter fixed inset-y-0 right-0 z-40 flex w-full ${width} flex-col border-l border-hairline bg-paper shadow-float`}
      >
        <header className="flex items-start justify-between gap-4 border-b border-hairline bg-surface px-5 py-4">
          <div className="min-w-0">
            <h2 className="flex items-center gap-2 text-lg font-semibold">
              {titleAdornment}
              {title}
            </h2>
            {subtitle && <p className="mt-0.5 text-small text-ink-secondary">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-control text-ink-secondary hover:bg-surface-subtle hover:text-ink"
            aria-label={`Close ${title}`}
          >
            <X size={16} strokeWidth={1.5} />
          </button>
        </header>
        {toolbar && <div className="border-b border-hairline bg-surface px-5 py-3">{toolbar}</div>}
        <div className="flex-1 overflow-y-auto">{children}</div>
      </aside>
    </>
  );
}
