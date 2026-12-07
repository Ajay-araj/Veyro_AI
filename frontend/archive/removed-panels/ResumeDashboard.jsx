import { useState } from "react";
import { Award, Briefcase, CheckCircle2, FileText, FolderGit2, GraduationCap, Trash2, Upload } from "lucide-react";
import {
  analyzeResumeStructured,
  deleteResume,
  extractApiError,
  uploadResumeFile,
} from "../api/veyroApi";
import { LoadingCard, StatusBanner } from "./StatusBanner";

export default function ResumeDashboard({
  resumes,
  selectedResumeId,
  setSelectedResumeId,
  onResumesChanged,
  onBackToChat,
}) {
  const [selectedFile, setSelectedFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadResult, setUploadResult] = useState(null);
  const [analyzingId, setAnalyzingId] = useState(null);
  const [deletingId, setDeletingId] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [statusMsg, setStatusMsg] = useState({ type: "", text: "" });

  async function handleUpload() {
    if (!selectedFile || uploading) return;
    setUploading(true);
    setStatusMsg({ type: "", text: "" });
    setUploadResult(null);

    try {
      const data = await uploadResumeFile(selectedFile);
      setUploadResult(data);
      setSelectedFile(null);
      if (data.id) {
        setSelectedResumeId(String(data.id));
      }
      await onResumesChanged();
      setStatusMsg({
        type: "success",
        text: `Uploaded '${data.filename}' (${data.text_length} characters extracted)${
          data.indexed ? " and indexed for chat" : ". It could not be indexed yet; use Index resumes in Knowledge"
        }.`,
      });
    } catch (error) {
      setStatusMsg({
        type: "error",
        text: extractApiError(error, "Unable to upload PDF resume."),
      });
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(resume) {
    if (deletingId !== null) return;
    const ok = window.confirm(
      `Delete '${resume.filename}'? This removes the file, its text and its search index entries. It cannot be undone.`
    );
    if (!ok) return;
    setDeletingId(resume.id);
    setStatusMsg({ type: "", text: "" });
    try {
      await deleteResume(resume.id);
      if (String(selectedResumeId) === String(resume.id)) {
        setSelectedResumeId("");
      }
      if (analysis?.resume_id === resume.id) {
        setAnalysis(null);
      }
      if (uploadResult?.id === resume.id) {
        setUploadResult(null);
      }
      await onResumesChanged();
      setStatusMsg({ type: "success", text: `Deleted '${resume.filename}'.` });
    } catch (error) {
      setStatusMsg({
        type: "error",
        text: extractApiError(error, "Unable to delete resume."),
      });
    } finally {
      setDeletingId(null);
    }
  }

  async function handleAnalyze(resumeId) {
    if (analyzingId !== null) return;
    setAnalyzingId(resumeId);
    setSelectedResumeId(String(resumeId));
    setStatusMsg({ type: "", text: "" });
    setAnalysis(null);

    try {
      const data = await analyzeResumeStructured({ resume_id: resumeId });
      setAnalysis(data);
      setStatusMsg({
        type: "success",
        text: `Completed grounded analysis for '${data.filename || "resume"}'${
          data.provider ? ` via ${data.provider}` : ""
        }.`,
      });
    } catch (error) {
      setStatusMsg({
        type: "error",
        text: extractApiError(error, "Unable to analyze resume."),
      });
    } finally {
      setAnalyzingId(null);
    }
  }

  return (
    <section className="flex-1 overflow-y-auto px-4 py-8">
      <div className="mx-auto max-w-4xl">
        <h2 className="mb-2 text-2xl font-bold">Resume Dashboard</h2>
        <p className="mb-6 text-sm text-gray-400">
          Upload PDF resumes, select your active resume, and extract structured skills, education, experience, and projects.
        </p>

        <StatusBanner
          type={statusMsg.type || "info"}
          message={statusMsg.text}
          onDismiss={() => setStatusMsg({ type: "", text: "" })}
        />

        {/* Upload PDF card */}
        <div className="mb-6 rounded-2xl border border-white/10 bg-[#111827] p-5">
          <label className="mb-3 block text-sm font-medium text-gray-200">
            Upload a new PDF resume
          </label>
          <div className="flex flex-wrap items-center gap-4">
            <input
              type="file"
              accept=".pdf,application/pdf"
              onChange={(e) => {
                setSelectedFile(e.target.files?.[0] || null);
                setUploadResult(null);
              }}
              className="block flex-1 text-sm text-gray-300"
            />
            <button
              type="button"
              onClick={handleUpload}
              disabled={!selectedFile || uploading}
              className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:cursor-not-allowed disabled:bg-gray-600"
            >
              <Upload size={16} />
              {uploading ? "Uploading..." : "Upload Resume"}
            </button>
          </div>
          {selectedFile && (
            <p className="mt-2 text-xs text-green-400">
              Selected: {selectedFile.name}
            </p>
          )}
        </div>

        {/* Upload preview */}
        {uploadResult && (
          <div className="mb-6 rounded-2xl border border-green-500/30 bg-[#111827] p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="font-semibold text-green-400">
                  Extracted Text Preview — {uploadResult.filename}
                </h3>
                <p className="text-xs text-gray-400">
                  {uploadResult.text_length} characters extracted
                </p>
              </div>
              {uploadResult.id && (
                <button
                  type="button"
                  onClick={() => handleAnalyze(uploadResult.id)}
                  disabled={analyzingId !== null}
                  className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
                >
                  {analyzingId === uploadResult.id ? "Analyzing..." : "Analyze Uploaded Resume"}
                </button>
              )}
            </div>
            <pre className="max-h-56 overflow-y-auto whitespace-pre-wrap rounded-xl border border-white/10 bg-[#080b14] p-3 text-xs text-gray-300">
              {uploadResult.extracted_text}
            </pre>
          </div>
        )}

        {/* Previously uploaded resumes */}
        <div className="mb-8">
          <h3 className="mb-4 text-lg font-semibold">Uploaded Resumes</h3>

          {resumes.length === 0 ? (
            <div className="rounded-2xl border border-white/10 bg-[#111827] p-6 text-center text-sm text-gray-400">
              No resumes uploaded yet. Upload a PDF above to get started.
            </div>
          ) : (
            <div className="space-y-3">
              {resumes.map((resume) => {
                const isSelected = String(selectedResumeId) === String(resume.id);
                return (
                  <div
                    key={resume.id}
                    className={`flex flex-wrap items-center justify-between gap-4 rounded-xl border p-4 transition ${
                      isSelected
                        ? "border-blue-500/60 bg-[#172033]"
                        : "border-white/10 bg-[#111827]"
                    }`}
                  >
                    <div className="flex items-center gap-3">
                      <FileText size={20} className="shrink-0 text-blue-400" />
                      <div>
                        <div className="flex items-center gap-2">
                          <p className="font-medium text-white">
                            {resume.filename}
                          </p>
                          {isSelected && (
                            <span className="inline-flex items-center gap-1 rounded-full bg-blue-500/20 px-2 py-0.5 text-[11px] text-blue-300">
                              <CheckCircle2 size={11} />
                              Active
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-gray-400">
                          ID #{resume.id} · {resume.text_length} characters extracted
                        </p>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setSelectedResumeId(String(resume.id))}
                        className="rounded-lg border border-white/10 px-3 py-2 text-xs text-gray-200 hover:bg-white/5"
                      >
                        {isSelected ? "Selected" : "Select"}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleAnalyze(resume.id)}
                        disabled={analyzingId !== null}
                        className="rounded-lg bg-blue-600 px-4 py-2 text-xs font-medium text-white hover:bg-blue-500 disabled:cursor-not-allowed disabled:bg-gray-600"
                      >
                        {analyzingId === resume.id ? "Analyzing..." : "Analyze Resume"}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDelete(resume)}
                        disabled={deletingId !== null}
                        aria-label={`Delete ${resume.filename}`}
                        className="inline-flex items-center gap-1 rounded-lg border border-red-500/30 px-3 py-2 text-xs text-red-300 hover:bg-red-500/10 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <Trash2 size={13} />
                        {deletingId === resume.id ? "Deleting..." : "Delete"}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Loading state */}
        {analyzingId !== null && (
          <div className="mb-8">
            <LoadingCard label="Extracting grounded resume details and feedback..." />
          </div>
        )}

        {/* Structured Resume Analysis display */}
        {analysis && analyzingId === null && (
          <div className="mb-8 space-y-5 rounded-2xl border border-blue-500/30 bg-[#111827] p-6">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 pb-4">
              <div>
                <h3 className="text-lg font-semibold text-blue-400">
                  Structured Resume Analysis
                </h3>
                <p className="text-xs text-gray-400">
                  {analysis.filename || `Resume #${analysis.resume_id}`}
                  {analysis.provider ? ` · Powered by ${analysis.provider}` : ""}
                </p>
              </div>
            </div>

            <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
              <p className="mb-1 text-xs font-semibold uppercase tracking-wider text-gray-400">
                Candidate Summary
              </p>
              <p className="text-sm leading-6 text-gray-200">
                {analysis.candidate_summary}
              </p>
            </div>

            <div>
              <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-400">
                Skills Extracted ({analysis.skills?.length || 0})
              </p>
              {analysis.skills?.length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  {analysis.skills.map((skill) => (
                    <span
                      key={skill}
                      className="rounded-lg border border-blue-500/30 bg-blue-500/10 px-3 py-1 text-xs text-blue-200"
                    >
                      {skill}
                    </span>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-gray-500">No skills listed in resume.</p>
              )}
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
                <h4 className="mb-2 flex items-center gap-2 text-sm font-semibold text-white">
                  <Briefcase size={15} className="text-blue-400" />
                  Experience
                </h4>
                {analysis.experience?.length > 0 ? (
                  <ul className="list-disc space-y-1.5 pl-4 text-xs leading-5 text-gray-300">
                    {analysis.experience.map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">None listed in resume.</p>
                )}
              </div>

              <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
                <h4 className="mb-2 flex items-center gap-2 text-sm font-semibold text-white">
                  <FolderGit2 size={15} className="text-blue-400" />
                  Projects
                </h4>
                {analysis.projects?.length > 0 ? (
                  <ul className="list-disc space-y-1.5 pl-4 text-xs leading-5 text-gray-300">
                    {analysis.projects.map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">None listed in resume.</p>
                )}
              </div>

              <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
                <h4 className="mb-2 flex items-center gap-2 text-sm font-semibold text-white">
                  <GraduationCap size={15} className="text-blue-400" />
                  Education
                </h4>
                {analysis.education?.length > 0 ? (
                  <ul className="list-disc space-y-1.5 pl-4 text-xs leading-5 text-gray-300">
                    {analysis.education.map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">None listed in resume.</p>
                )}
              </div>

              <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
                <h4 className="mb-2 flex items-center gap-2 text-sm font-semibold text-white">
                  <Award size={15} className="text-blue-400" />
                  Certifications
                </h4>
                {analysis.certifications?.length > 0 ? (
                  <ul className="list-disc space-y-1.5 pl-4 text-xs leading-5 text-gray-300">
                    {analysis.certifications.map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-gray-500">None listed in resume.</p>
                )}
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-green-500/20 bg-green-500/5 p-4">
                <h4 className="mb-2 text-sm font-semibold text-green-400">
                  Key Strengths
                </h4>
                <ul className="list-disc space-y-1.5 pl-4 text-xs leading-5 text-gray-200">
                  {(analysis.strengths || []).map((item, idx) => (
                    <li key={idx}>{item}</li>
                  ))}
                </ul>
              </div>

              <div className="rounded-xl border border-amber-500/20 bg-amber-500/5 p-4">
                <h4 className="mb-2 text-sm font-semibold text-amber-300">
                  Areas for Improvement
                </h4>
                <ul className="list-disc space-y-1.5 pl-4 text-xs leading-5 text-gray-200">
                  {(analysis.areas_for_improvement || []).map((item, idx) => (
                    <li key={idx}>{item}</li>
                  ))}
                </ul>
              </div>
            </div>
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
