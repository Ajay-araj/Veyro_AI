import { useState } from "react";
import { Target } from "lucide-react";
import { analyzeSkillGaps, extractApiError } from "../api/veyroApi";
import { LoadingCard, SourceCitations, StatusBanner } from "./StatusBanner";

export default function SkillGapPanel({
  resumes,
  savedJobs,
  selectedResumeId,
  setSelectedResumeId,
  selectedJobId,
  setSelectedJobId,
  onBackToChat,
}) {
  const [targetRole, setTargetRole] = useState("");
  const [customJd, setCustomJd] = useState("");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [result, setResult] = useState(null);

  async function handleAnalyze() {
    if (loading) return;
    setErrorMsg("");

    const effResumeId = selectedResumeId
      ? Number(selectedResumeId)
      : resumes[0]?.id || null;
    if (!effResumeId) {
      setErrorMsg("Please upload or select a resume first.");
      return;
    }
    if (!targetRole.trim()) {
      setErrorMsg("Please enter a target job role.");
      return;
    }

    setLoading(true);
    setResult(null);
    try {
      const data = await analyzeSkillGaps({
        resume_id: effResumeId,
        target_role: targetRole.trim(),
        job_description_id: customJd.trim()
          ? null
          : selectedJobId
            ? Number(selectedJobId)
            : null,
        job_description: customJd.trim() || null,
        use_rag: true,
      });
      setResult(data);
    } catch (error) {
      setErrorMsg(extractApiError(error, "Unable to run skill gap analysis."));
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="flex-1 overflow-y-auto px-4 py-8">
      <div className="mx-auto max-w-4xl">
        <h2 className="mb-2 text-2xl font-bold">Skill Gap Analysis</h2>
        <p className="mb-6 text-sm text-gray-400">
          Identify missing skills for your target role, distinguishing resume evidence from AI-suggested skills.
        </p>

        <StatusBanner
          type="error"
          message={errorMsg}
          onDismiss={() => setErrorMsg("")}
        />

        <div className="mb-6 rounded-2xl border border-white/10 bg-[#111827] p-5">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="mb-1.5 block text-xs text-gray-400">
                Target Role *
              </label>
              <input
                value={targetRole}
                onChange={(e) => setTargetRole(e.target.value)}
                placeholder="e.g. AI Backend Engineer"
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              />
            </div>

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
                Optional Job Description
              </label>
              <select
                value={selectedJobId}
                onChange={(e) => setSelectedJobId(e.target.value)}
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              >
                <option value="">None (role-based analysis)</option>
                {savedJobs.map((j) => (
                  <option key={j.id} value={String(j.id)}>
                    {j.title}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <textarea
            rows={3}
            value={customJd}
            onChange={(e) => setCustomJd(e.target.value)}
            placeholder="Optional: paste specific job description requirements..."
            className="mt-4 w-full rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
          />

          <button
            type="button"
            onClick={handleAnalyze}
            disabled={loading}
            className="mt-4 inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
          >
            <Target size={16} />
            {loading ? "Analyzing Gaps..." : "Analyze Skill Gaps"}
          </button>
        </div>

        {loading && (
          <div className="mb-6">
            <LoadingCard label="Evaluating existing skills and prioritized gaps..." />
          </div>
        )}

        {result && !loading && (
          <div className="mb-8 space-y-5 rounded-2xl border border-blue-500/30 bg-[#111827] p-6">
            <div className="border-b border-white/10 pb-4">
              <h3 className="text-lg font-semibold text-white">
                Skill Gap Report — {result.target_role}
              </h3>
              <p className="mt-1 text-sm text-gray-300">{result.summary}</p>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-green-500/20 bg-green-500/5 p-4">
                <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-green-400">
                  Existing Skills Found in Resume
                </h4>
                <div className="flex flex-wrap gap-1.5">
                  {(result.existing_skills_from_resume || []).map((s) => (
                    <span
                      key={s}
                      className="rounded-md border border-green-500/30 bg-green-500/10 px-2.5 py-1 text-xs text-green-200"
                    >
                      {s}
                    </span>
                  ))}
                </div>
                {result.existing_skills_from_memories?.length > 0 && (
                  <div className="mt-3 border-t border-white/10 pt-2">
                    <p className="mb-1 text-[11px] text-gray-400">
                      From Saved Memories:
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {result.existing_skills_from_memories.map((m) => (
                        <span
                          key={m}
                          className="rounded-md bg-white/10 px-2 py-0.5 text-xs text-gray-300"
                        >
                          {m}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
                <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-blue-300">
                  Required &amp; AI-Suggested Skills
                </h4>
                {result.required_skills_from_job?.length > 0 && (
                  <div className="mb-3">
                    <p className="mb-1 text-[11px] text-gray-400">
                      Explicitly Required by Job:
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {result.required_skills_from_job.map((s) => (
                        <span
                          key={s}
                          className="rounded-md border border-blue-500/30 bg-blue-500/10 px-2 py-0.5 text-xs text-blue-200"
                        >
                          {s}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
                {result.ai_inferred_role_skills?.length > 0 && (
                  <div>
                    <p className="mb-1 text-[11px] text-gray-400">
                      AI-Suggested for Role:
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {result.ai_inferred_role_skills.map((s) => (
                        <span
                          key={s}
                          className="rounded-md border border-purple-500/30 bg-purple-500/10 px-2 py-0.5 text-xs text-purple-200"
                        >
                          {s}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* Prioritized missing skills */}
            <div>
              <h4 className="mb-3 text-sm font-semibold text-white">
                Missing Skills &amp; Learning Directions ({result.missing_skills?.length || 0})
              </h4>
              {result.missing_skills?.length === 0 ? (
                <p className="text-sm text-gray-400">No missing skills identified.</p>
              ) : (
                <div className="space-y-3">
                  {result.missing_skills.map((gap) => (
                    <div
                      key={gap.skill}
                      className="rounded-xl border border-white/10 bg-[#080b14] p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-white">{gap.skill}</span>
                        <div className="flex items-center gap-2 text-xs">
                          <span className="rounded-full bg-white/5 px-2.5 py-0.5 text-gray-400">
                            {gap.source === "job_description"
                              ? "From Job Description"
                              : "AI Suggested"}
                          </span>
                          <span
                            className={`rounded-full px-2.5 py-0.5 font-medium uppercase ${
                              gap.priority === "high"
                                ? "bg-rose-500/15 text-rose-300"
                                : gap.priority === "medium"
                                  ? "bg-amber-500/15 text-amber-300"
                                  : "bg-blue-500/15 text-blue-300"
                            }`}
                          >
                            {gap.priority} priority
                          </span>
                        </div>
                      </div>
                      <p className="mt-2 text-xs text-gray-300">
                        <span className="font-medium text-gray-400">Gap:</span>{" "}
                        {gap.gap_explanation}
                      </p>
                      <p className="mt-1 text-xs text-blue-300">
                        <span className="font-medium text-blue-400">Direction:</span>{" "}
                        {gap.suggested_learning_direction}
                      </p>
                    </div>
                  ))}
                </div>
              )}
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
