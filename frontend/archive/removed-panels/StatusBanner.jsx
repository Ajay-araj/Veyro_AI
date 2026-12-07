import { AlertCircle, CheckCircle2, Loader2 } from "lucide-react";

export function StatusBanner({ type = "info", message, onDismiss }) {
  if (!message) return null;

  const styles = {
    error: "border-red-500/30 bg-red-500/10 text-red-300",
    success: "border-green-500/30 bg-green-500/10 text-green-300",
    info: "border-blue-500/30 bg-blue-500/10 text-blue-300",
  };

  return (
    <div
      className={`mb-4 flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-sm ${
        styles[type] || styles.info
      }`}
    >
      <div className="flex items-center gap-2.5">
        {type === "error" ? (
          <AlertCircle size={17} className="shrink-0" />
        ) : (
          <CheckCircle2 size={17} className="shrink-0" />
        )}
        <span>{message}</span>
      </div>
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          className="text-xs opacity-75 hover:opacity-100"
        >
          Dismiss
        </button>
      )}
    </div>
  );
}

export function LoadingCard({ label = "Loading..." }) {
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-white/10 bg-[#111827] p-5 text-sm text-blue-300">
      <Loader2 size={18} className="animate-spin shrink-0" />
      <span>{label}</span>
    </div>
  );
}

export function SourceCitations({ sources, title = "Retrieved Evidence Sources" }) {
  if (!sources || sources.length === 0) return null;

  return (
    <div className="mt-4 border-t border-white/10 pt-3">
      <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-blue-400">
        {title}
      </p>
      <div className="flex flex-wrap gap-2">
        {sources.map((src, idx) => (
          <div
            key={`${src.source_type}-${src.source_id}-${src.chunk_index ?? idx}`}
            className="rounded-lg border border-white/10 bg-[#080b14] px-2.5 py-1.5 text-xs text-gray-300"
          >
            <span className="font-medium capitalize text-blue-300">
              {String(src.source_type || "").replace("_", " ")}
            </span>
            {" · "}
            <span>{src.title || src.filename}</span>
            {src.page_number != null && (
              <span className="text-gray-400">{` · Page ${src.page_number}`}</span>
            )}
            <span className="text-gray-500">
              {` · ${Math.round((src.relevance_score || 0) * 100)}% match`}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
