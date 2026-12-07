import { useState } from "react";
import { Scale } from "lucide-react";
import { extractApiError, matchResumeToJob } from "../api/veyroApi";
import { LoadingCard, SourceCitations, StatusBanner } from "./StatusBanner";

export default function JobMatchPanel({
  resumes,
  savedJobs,
  selectedResumeId,
  setSelectedResumeId,
  selectedJobId,
  setSelectedJobId,
  onBackToChat,
}) {
  const [customJd, setCustomJd] = useState("");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [result, setResult] = useState(null);

  async function handleMatch() {
    if (loading) return;
    setErrorMsg("");

    const effResumeId = selectedResumeId
      ? Number(selectedResumeId)
      : resumes[0]?.id || null;

    if (!effResumeId) {
      setErrorMsg("Please upload or select a resume first.");
      return;
    }

    if (!selectedJobId && !customJd.trim()) {
      setErrorMsg("Select a saved job description or paste a job description.");
      return;
    }

    setLoading(true);
    setResult(null);
    try {
      const data = await matchResumeToJob({
        resume_id: effResumeId,
        job_description_id: customJd.trim() ? null : Number(selectedJobId),
        job_description: customJd.trim() || null,
        use_rag: true,
      });
      setResult(data);
    } catch (error) {
      setErrorMsg(extractApiError(error, "Unable to complete job matching."));
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="flex-1 overflow-y-auto px-4 py-8">
      <div className="mx-auto max-w-4xl">
        <h2 className="mb-2 text-2xl font-bold">Job Matching</h2>
        <p className="mb-6 text-sm text-gray-400">
          Compare your resume against a job description with transparent weighted scoring and grounded evidence.
        </p>

        <StatusBanner
          type="error"
          message={errorMsg}
          onDismiss={() => setErrorMsg("")}
        />

        <div className="mb-6 rounded-2xl border border-white/10 bg-[#111827] p-5">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs text-gray-400">
                Select Resume
              </label>
              <select
                value={selectedResumeId}
                onChange={(e) => setSelectedResumeId(e.target.value)}
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              >
                <option value="">
                  {resumes[0] ? `Latest (${resumes[0].filename})` : "No resume uploaded"}
                </option>
                {resumes.map((r) => (
                  <option key={r.id} value={String(r.id)}>
                    {r.filename}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1.5 block text-xs text-gray-400">
                Saved Job Description
              </label>
              <select
                value={selectedJobId}
                onChange={(e) => setSelectedJobId(e.target.value)}
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              >
                <option value="">-- Select saved job (or paste below) --</option>
                {savedJobs.map((j) => (
                  <option key={j.id} value={String(j.id)}>
                    {j.title}
                    {j.company ? ` (${j.company})` : ""}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="mt-4">
            <label className="mb-1.5 block text-xs text-gray-400">
              Or paste a Job Description (overrides saved selection if filled)
            </label>
            <textarea
              rows={4}
              value={customJd}
              onChange={(e) => setCustomJd(e.target.value)}
              placeholder="Paste full job description requirements and responsibilities..."
              className="w-full rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
            />
          </div>

          <button
            type="button"
            onClick={handleMatch}
            disabled={loading}
            className="mt-4 inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
          >
            <Scale size={16} />
            {loading ? "Matching..." : "Compare & Score Match"}
          </button>
        </div>

        {loading && (
          <div className="mb-6">
            <LoadingCard label="Comparing resume skills and project evidence against job requirements..." />
          </div>
        )}

        {result && !loading && (
          <div className="mb-8 space-y-5 rounded-2xl border border-blue-500/30 bg-[#111827] p-6">
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-white/10 pb-4">
              <div>
                <h3 className="text-lg font-semibold text-white">
                  {result.job_title || "Job Match Result"}
                </h3>
                <p className="text-xs text-gray-400">
                  Resume: {result.filename || `#${result.resume_id}`}
                  {result.provider ? ` · via ${result.provider}` : ""}
                </p>
              </div>
              <div className="rounded-xl border border-blue-500/40 bg-blue-500/15 px-4 py-2 text-center">
                <p className="text-2xl font-bold text-blue-300">
                  {result.overall_match_score}%
                </p>
                <p className="text-[11px] text-gray-400">Overall Match</p>
              </div>
            </div>

            {/* Score bar */}
            <div>
              <div className="h-2.5 w-full overflow-hidden rounded-full bg-[#080b14]">
                <div
                  className="h-full rounded-full bg-blue-500"
                  style={{ width: `${Math.min(100, Math.max(0, result.overall_match_score))}%` }}
                />
              </div>
              {result.score_breakdown && (
                <div className="mt-3 grid grid-cols-1 gap-2 text-xs sm:grid-cols-3">
                  <div className="rounded-lg border border-white/10 bg-[#080b14] p-3">
                    <span className="text-gray-400">Required Skills:</span>{" "}
                    <span className="font-semibold text-white">
                      {result.score_breakdown.required_skills_score}%
                    </span>
                  </div>
                  <div className="rounded-lg border border-white/10 bg-[#080b14] p-3">
                    <span className="text-gray-400">Preferred Skills:</span>{" "}
                    <span className="font-semibold text-white">
                      {result.score_breakdown.preferred_skills_score}%
                    </span>
                  </div>
                  <div className="rounded-lg border border-white/10 bg-[#080b14] p-3">
                    <span className="text-gray-400">Experience Alignment:</span>{" "}
                    <span className="font-semibold text-white">
                      {result.score_breakdown.experience_evidence_score}%
                    </span>
                  </div>
                </div>
              )}
            </div>

            {(result.near_match || result.unverified_skills?.length > 0) && (
              <div className="space-y-2 text-xs">
                {result.near_match && result.missing_required_count > 0 && (
                  <p className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-emerald-200">
                    Near match: only {result.missing_required_count} required skill
                    {result.missing_required_count === 1 ? "" : "s"} missing.
                  </p>
                )}
                {result.unverified_skills?.length > 0 && (
                  <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-amber-200">
                    Counted as partial because they weren't found in your resume text:{" "}
                    {result.unverified_skills.join(", ")}
                  </p>
                )}
              </div>
            )}

            <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
              <p className="mb-1 text-xs font-semibold uppercase tracking-wider text-gray-400">
                Explanation
              </p>
              <p className="text-sm leading-6 text-gray-200">
                {result.explanation}
              </p>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-green-500/20 bg-green-500/5 p-4">
                <h4 className="mb-2 text-sm font-semibold text-green-400">
                  Matching Skills ({result.matching_skills?.length || 0})
                </h4>
                <div className="flex flex-wrap gap-1.5">
                  {(result.matching_skills || []).map((s) => (
                    <span
                      key={s}
                      className="rounded-md border border-green-500/30 bg-green-500/10 px-2.5 py-1 text-xs text-green-200"
                    >
                      {s}
                    </span>
                  ))}
                  {(!result.matching_skills || result.matching_skills.length === 0) && (
                    <span className="text-xs text-gray-500">None identified.</span>
                  )}
                </div>
              </div>

              <div className="rounded-xl border border-rose-500/20 bg-rose-500/5 p-4">
                <h4 className="mb-2 text-sm font-semibold text-rose-300">
                  Missing Skills ({result.missing_skills?.length || 0})
                </h4>
                <div className="flex flex-wrap gap-1.5">
                  {(result.missing_skills || []).map((s) => (
                    <span
                      key={s}
                      className="rounded-md border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-xs text-rose-200"
                    >
                      {s}
                    </span>
                  ))}
                  {(!result.missing_skills || result.missing_skills.length === 0) && (
                    <span className="text-xs text-gray-500">None missing.</span>
                  )}
                </div>
              </div>
            </div>

            {result.partially_matching_skills?.length > 0 && (
              <div className="rounded-xl border border-amber-500/20 bg-amber-500/5 p-4">
                <h4 className="mb-2 text-sm font-semibold text-amber-300">
                  Partially Matching Skills
                </h4>
                <div className="space-y-2 text-xs">
                  {result.partially_matching_skills.map((p) => (
                    <div
                      key={p.skill}
                      className="rounded-lg border border-white/10 bg-[#080b14] p-3"
                    >
                      <p className="font-semibold text-white">{p.skill}</p>
                      <p className="mt-1 text-gray-300">
                        Resume evidence: {p.resume_evidence}
                      </p>
                      <p className="mt-0.5 text-gray-400">Note: {p.reason}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
                <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-400">
                  Relevant Experience Evidence
                </h4>
                {result.relevant_experience_evidence?.length > 0 ? (
                  <ul className="list-disc space-y-1 pl-4 text-xs text-gray-300">
                    {result.relevant_experience_evidence.map((e, i) => (
                      <li key={i}>{e}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">None highlighted.</p>
                )}
              </div>

              <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
                <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-400">
                  Relevant Project Evidence
                </h4>
                {result.relevant_project_evidence?.length > 0 ? (
                  <ul className="list-disc space-y-1 pl-4 text-xs text-gray-300">
                    {result.relevant_project_evidence.map((p, i) => (
                      <li key={i}>{p}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">None highlighted.</p>
                )}
              </div>
            </div>

            <SourceCitations sources={result.rag_sources} />
          </div>
        )}

        <button
          type="button"
          onClick={onBackToChat}
          className="rounded-xl border border-white/10 px-5 py-3 text-sm text-gray-300 hover:bg-white/5"
        >
          Back to Career Agent
        </button>
      </div>
    </section>
  );
}
