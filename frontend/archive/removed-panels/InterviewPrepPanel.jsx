import { useState } from "react";
import { AlertTriangle, MessageSquareCode } from "lucide-react";
import { extractApiError, prepareInterview } from "../api/veyroApi";
import { LoadingCard, SourceCitations, StatusBanner } from "./StatusBanner";

function QuestionSection({ title, items }) {
  if (!items || items.length === 0) return null;

  return (
    <div className="rounded-2xl border border-white/10 bg-[#111827] p-5">
      <h4 className="mb-4 text-base font-semibold text-blue-400">
        {title} ({items.length})
      </h4>
      <div className="space-y-4">
        {items.map((item, idx) => (
          <div
            key={idx}
            className="rounded-xl border border-white/10 bg-[#080b14] p-4"
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <p className="text-sm font-semibold text-white">
                {idx + 1}. {item.question}
              </p>
              <span className="rounded-full bg-blue-500/10 px-2.5 py-0.5 text-[11px] text-blue-300">
                {item.focus_area}
              </span>
            </div>

            <p className="mt-2.5 text-xs leading-6 text-gray-300">
              <span className="font-semibold text-gray-200">
                Answer Guidance:
              </span>{" "}
              {item.sample_answer_guidance}
            </p>

            {item.missing_info_note && (
              <div className="mt-2.5 flex items-start gap-2 rounded-lg border border-amber-500/20 bg-amber-500/5 px-3 py-2 text-xs text-amber-200">
                <AlertTriangle size={14} className="mt-0.5 shrink-0 text-amber-400" />
                <span>
                  <strong>Detail to provide:</strong> {item.missing_info_note}
                </span>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

export default function InterviewPrepPanel({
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
  const [prep, setPrep] = useState(null);

  async function handleGenerate() {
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
      setErrorMsg(
        "Select a saved job description or paste the target job role / description."
      );
      return;
    }

    setLoading(true);
    setPrep(null);
    try {
      const data = await prepareInterview({
        resume_id: effResumeId,
        job_description_id: customJd.trim() ? null : Number(selectedJobId),
        job_description: customJd.trim() || null,
        use_rag: true,
      });
      setPrep(data);
    } catch (error) {
      setErrorMsg(
        extractApiError(error, "Unable to generate interview preparation material.")
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="flex-1 overflow-y-auto px-4 py-8">
      <div className="mx-auto max-w-4xl">
        <h2 className="mb-2 text-2xl font-bold">Interview Preparation</h2>
        <p className="mb-6 text-sm text-gray-400">
          Generate tailored technical, HR, project, and concept questions with grounded answer guidance.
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
                <option value="">-- Select saved job (or enter below) --</option>
                {savedJobs.map((j) => (
                  <option key={j.id} value={String(j.id)}>
                    {j.title}
                    {j.company ? ` (${j.company})` : ""}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <textarea
            rows={4}
            value={customJd}
            onChange={(e) => setCustomJd(e.target.value)}
            placeholder="Or paste target job description / role requirements..."
            className="mt-4 w-full rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
          />

          <button
            type="button"
            onClick={handleGenerate}
            disabled={loading}
            className="mt-4 inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
          >
            <MessageSquareCode size={16} />
            {loading ? "Preparing Questions..." : "Generate Interview Prep"}
          </button>
        </div>

        {loading && (
          <div className="mb-6">
            <LoadingCard label="Preparing grounded interview questions and answer guidance..." />
          </div>
        )}

        {prep && !loading && (
          <div className="mb-8 space-y-5">
            {prep.areas_to_prepare?.length > 0 && (
              <div className="rounded-2xl border border-blue-500/30 bg-[#111827] p-5">
                <h3 className="mb-2 text-base font-semibold text-white">
                  Key Areas to Prepare
                  {prep.job_title ? ` — ${prep.job_title}` : ""}
                </h3>
                <div className="flex flex-wrap gap-2">
                  {prep.areas_to_prepare.map((area) => (
                    <span
                      key={area}
                      className="rounded-lg border border-blue-500/30 bg-blue-500/10 px-3 py-1 text-xs text-blue-200"
                    >
                      {area}
                    </span>
                  ))}
                </div>
              </div>
            )}

            <QuestionSection
              title="Technical Questions"
              items={prep.technical_questions}
            />
            <QuestionSection
              title="Project & Experience Questions"
              items={prep.project_and_experience_questions}
            />
            <QuestionSection
              title="Concept-Based Questions"
              items={prep.concept_questions}
            />
            <QuestionSection title="HR Questions" items={prep.hr_questions} />

            {prep.rag_sources?.length > 0 && (
              <div className="rounded-2xl border border-white/10 bg-[#111827] p-5">
                <SourceCitations sources={prep.rag_sources} />
              </div>
            )}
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
