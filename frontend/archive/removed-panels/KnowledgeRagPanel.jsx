import { useState } from "react";
import { BookOpen, BriefcaseBusiness, Search } from "lucide-react";
import {
  extractApiError,
  indexMemoriesForRag,
  indexResumesForRag,
  saveAndIndexJob,
  saveAndIndexResource,
  searchRag,
} from "../api/veyroApi";
import { LoadingCard, StatusBanner } from "./StatusBanner";

export default function KnowledgeRagPanel({
  ragStatus,
  ragStatusLoading,
  savedJobs,
  savedResources,
  onRefreshRag,
  onJobsChanged,
  onResourcesChanged,
  onBackToChat,
}) {
  const [ragIndexing, setRagIndexing] = useState(false);
  const [statusMsg, setStatusMsg] = useState({ type: "", text: "" });
  const [ragQuery, setRagQuery] = useState("");
  const [ragSearchLoading, setRagSearchLoading] = useState(false);
  const [ragResults, setRagResults] = useState([]);
  const [ragSearched, setRagSearched] = useState(false);

  const [jobTitle, setJobTitle] = useState("");
  const [jobCompany, setJobCompany] = useState("");
  const [jobDescription, setJobDescription] = useState("");
  const [jobSaving, setJobSaving] = useState(false);

  const [resourceTitle, setResourceTitle] = useState("");
  const [resourceFilename, setResourceFilename] = useState("");
  const [resourceSourceInfo, setResourceSourceInfo] = useState("");
  const [resourceContent, setResourceContent] = useState("");
  const [resourceSaving, setResourceSaving] = useState(false);

  async function handleIndexResumes() {
    if (ragIndexing) return;
    setRagIndexing(true);
    setStatusMsg({ type: "", text: "" });
    try {
      const data = await indexResumesForRag();
      setStatusMsg({
        type: "success",
        text: `Resumes: ${data.indexed} indexed, ${data.updated} updated, ${data.skipped_duplicate} already up-to-date (${data.total_chunks} chunks).`,
      });
      await onRefreshRag();
    } catch (error) {
      setStatusMsg({
        type: "error",
        text: extractApiError(error, "Unable to index resumes."),
      });
    } finally {
      setRagIndexing(false);
    }
  }

  async function handleIndexMemories() {
    if (ragIndexing) return;
    setRagIndexing(true);
    setStatusMsg({ type: "", text: "" });
    try {
      const data = await indexMemoriesForRag();
      setStatusMsg({
        type: "success",
        text: `Memories: ${data.indexed} indexed, ${data.updated} updated, ${data.skipped_duplicate} already up-to-date (${data.total_chunks} chunks).`,
      });
      await onRefreshRag();
    } catch (error) {
      setStatusMsg({
        type: "error",
        text: extractApiError(error, "Unable to index memories."),
      });
    } finally {
      setRagIndexing(false);
    }
  }

  async function handleSaveJob() {
    if (!jobTitle.trim() || !jobDescription.trim() || jobSaving) {
      setStatusMsg({
        type: "error",
        text: "Please enter both job title and job description.",
      });
      return;
    }
    setJobSaving(true);
    setStatusMsg({ type: "", text: "" });
    try {
      const data = await saveAndIndexJob({
        title: jobTitle.trim(),
        company: jobCompany.trim() || null,
        description: jobDescription.trim(),
      });
      setJobTitle("");
      setJobCompany("");
      setJobDescription("");
      setStatusMsg({
        type: "success",
        text: `Job "${data.title}" saved and indexed (${data.chunks_indexed} chunks).`,
      });
      await Promise.all([onJobsChanged(), onRefreshRag()]);
    } catch (error) {
      setStatusMsg({
        type: "error",
        text: extractApiError(error, "Unable to save and index job description."),
      });
    } finally {
      setJobSaving(false);
    }
  }

  async function handleSaveResource() {
    if (
      !resourceTitle.trim() ||
      !resourceFilename.trim() ||
      !resourceContent.trim() ||
      resourceSaving
    ) {
      setStatusMsg({
        type: "error",
        text: "Please enter title, filename, and content for the learning resource.",
      });
      return;
    }
    setResourceSaving(true);
    setStatusMsg({ type: "", text: "" });
    try {
      const data = await saveAndIndexResource({
        title: resourceTitle.trim(),
        filename: resourceFilename.trim(),
        source_info: resourceSourceInfo.trim() || null,
        content: resourceContent.trim(),
      });
      setResourceTitle("");
      setResourceFilename("");
      setResourceSourceInfo("");
      setResourceContent("");
      setStatusMsg({
        type: "success",
        text: `Resource "${data.title}" saved and indexed (${data.chunks_indexed} chunks).`,
      });
      await Promise.all([onResourcesChanged(), onRefreshRag()]);
    } catch (error) {
      setStatusMsg({
        type: "error",
        text: extractApiError(error, "Unable to save learning resource."),
      });
    } finally {
      setResourceSaving(false);
    }
  }

  async function handleSearch() {
    const query = ragQuery.trim();
    if (!query || ragSearchLoading) return;
    setRagSearchLoading(true);
    setRagSearched(true);
    setStatusMsg({ type: "", text: "" });
    try {
      const data = await searchRag({ query });
      setRagResults(data.results || []);
    } catch (error) {
      setStatusMsg({
        type: "error",
        text: extractApiError(error, "Unable to search knowledge base."),
      });
    } finally {
      setRagSearchLoading(false);
    }
  }

  return (
    <section className="flex-1 overflow-y-auto px-4 py-8">
      <div className="mx-auto max-w-4xl">
        <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="mb-1 text-2xl font-bold">Knowledge &amp; RAG</h2>
            <p className="text-sm text-gray-400">
              Index resumes, memories, job descriptions, and career resources for grounded retrieval.
            </p>
          </div>
          <button
            type="button"
            onClick={onRefreshRag}
            disabled={ragStatusLoading}
            className="rounded-xl border border-white/10 px-4 py-2 text-xs text-gray-300 hover:bg-white/5 disabled:opacity-50"
          >
            {ragStatusLoading ? "Refreshing..." : "Refresh Status"}
          </button>
        </div>

        <StatusBanner
          type={statusMsg.type || "info"}
          message={statusMsg.text}
          onDismiss={() => setStatusMsg({ type: "", text: "" })}
        />

        {/* Index status */}
        <div className="mb-6 rounded-2xl border border-white/10 bg-[#111827] p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">RAG Index Status</h3>
            {ragStatus && (
              <span className="rounded-full bg-green-500/10 px-3 py-1 text-xs font-medium text-green-400">
                {ragStatus.status} · {ragStatus.total_chunks} chunks ·{" "}
                {ragStatus.embedding?.model || "local"}
              </span>
            )}
          </div>

          {ragStatusLoading ? (
            <LoadingCard label="Loading RAG status..." />
          ) : !ragStatus ? (
            <p className="text-sm text-red-400">
              Unable to load RAG index status from backend.
            </p>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              {[
                { key: "resumes", label: "Resumes" },
                { key: "memories", label: "Memories" },
                { key: "job_descriptions", label: "Job Descriptions" },
                { key: "learning_resources", label: "Learning Resources" },
              ].map(({ key, label }) => {
                const stat = ragStatus.sources?.[key] || {};
                return (
                  <div
                    key={key}
                    className="rounded-xl border border-white/10 bg-[#080b14] p-4"
                  >
                    <p className="text-xs text-gray-400">{label}</p>
                    <p className="mt-1 text-xl font-bold text-white">
                      {stat.indexed_documents ?? 0}{" "}
                      <span className="text-xs font-normal text-gray-500">
                        / {stat.stored_in_db ?? 0} stored
                      </span>
                    </p>
                    <p className="mt-1 text-xs text-blue-400">
                      {stat.indexed_chunks ?? 0} chunks indexed
                    </p>
                  </div>
                );
              })}
            </div>
          )}

          <div className="mt-5 flex flex-wrap gap-3">
            <button
              type="button"
              onClick={handleIndexResumes}
              disabled={ragIndexing}
              className="rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
            >
              {ragIndexing ? "Indexing..." : "Index Uploaded Resumes"}
            </button>
            <button
              type="button"
              onClick={handleIndexMemories}
              disabled={ragIndexing}
              className="rounded-xl border border-white/10 bg-[#080b14] px-4 py-2.5 text-sm font-medium text-gray-200 hover:bg-white/5 disabled:opacity-50"
            >
              {ragIndexing ? "Indexing..." : "Index Saved Memories"}
            </button>
          </div>
        </div>

        {/* RAG Search */}
        <div className="mb-6 rounded-2xl border border-white/10 bg-[#111827] p-5">
          <h3 className="mb-3 flex items-center gap-2 font-semibold">
            <Search size={17} className="text-blue-400" />
            Test Document Retrieval (RAG Search)
          </h3>

          <div className="flex flex-wrap gap-3">
            <input
              value={ragQuery}
              onChange={(e) => setRagQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") handleSearch();
              }}
              placeholder="Ask a career question to inspect retrieved chunks..."
              className="min-w-0 flex-1 rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
            />
            <button
              type="button"
              onClick={handleSearch}
              disabled={!ragQuery.trim() || ragSearchLoading}
              className="rounded-xl bg-blue-600 px-5 py-3 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
            >
              {ragSearchLoading ? "Searching..." : "Search"}
            </button>
          </div>

          {ragSearched && !ragSearchLoading && (
            <div className="mt-4 space-y-3">
              {ragResults.length === 0 ? (
                <p className="text-sm text-gray-400">
                  No relevant chunks exceeded the relevance threshold.
                </p>
              ) : (
                ragResults.map((hit, idx) => (
                  <div
                    key={`${hit.source_type}-${hit.source_id}-${hit.chunk_index}-${idx}`}
                    className="rounded-xl border border-white/10 bg-[#080b14] p-4"
                  >
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="font-medium text-blue-400">
                        {hit.source_type.replace("_", " ").toUpperCase()} ·{" "}
                        {hit.title || hit.filename}
                        {hit.page_number != null ? ` · Page ${hit.page_number}` : ""}
                      </span>
                      <span className="rounded-full bg-blue-500/10 px-2.5 py-0.5 text-blue-300">
                        Score: {(hit.relevance_score * 100).toFixed(1)}%
                      </span>
                    </div>
                    <p className="whitespace-pre-wrap text-sm leading-6 text-gray-200">
                      {hit.text}
                    </p>
                  </div>
                ))
              )}
            </div>
          )}
        </div>

        {/* Save & Index Job Description */}
        <div className="mb-6 rounded-2xl border border-white/10 bg-[#111827] p-5">
          <h3 className="mb-4 flex items-center gap-2 font-semibold">
            <BriefcaseBusiness size={17} className="text-blue-400" />
            Save &amp; Index Job Description
          </h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <input
              value={jobTitle}
              onChange={(e) => setJobTitle(e.target.value)}
              placeholder="Job title (e.g. Junior AI Engineer)"
              className="rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
            />
            <input
              value={jobCompany}
              onChange={(e) => setJobCompany(e.target.value)}
              placeholder="Company (optional)"
              className="rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
            />
          </div>
          <textarea
            value={jobDescription}
            onChange={(e) => setJobDescription(e.target.value)}
            placeholder="Paste job description requirements..."
            rows={3}
            className="mt-3 w-full rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
          />
          <button
            type="button"
            onClick={handleSaveJob}
            disabled={jobSaving}
            className="mt-3 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
          >
            {jobSaving ? "Saving..." : "Save & Index Job"}
          </button>

          {savedJobs.length > 0 && (
            <div className="mt-4 space-y-2 border-t border-white/10 pt-4">
              {savedJobs.map((job) => (
                <div
                  key={job.id}
                  className="rounded-xl border border-white/10 bg-[#080b14] p-3 text-xs"
                >
                  <p className="font-semibold text-white">
                    #{job.id} · {job.title}
                    {job.company ? ` — ${job.company}` : ""}
                  </p>
                  <p className="mt-1 line-clamp-2 text-gray-400">
                    {job.description}
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Save & Index Learning Resource */}
        <div className="mb-6 rounded-2xl border border-white/10 bg-[#111827] p-5">
          <h3 className="mb-4 flex items-center gap-2 font-semibold">
            <BookOpen size={17} className="text-blue-400" />
            Save &amp; Index Career Learning Resource
          </h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <input
              value={resourceTitle}
              onChange={(e) => setResourceTitle(e.target.value)}
              placeholder="Resource title"
              className="rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
            />
            <input
              value={resourceFilename}
              onChange={(e) => setResourceFilename(e.target.value)}
              placeholder="Filename (e.g. ml_guide.md)"
              className="rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
            />
            <input
              value={resourceSourceInfo}
              onChange={(e) => setResourceSourceInfo(e.target.value)}
              placeholder="Source notes (optional)"
              className="rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
            />
          </div>
          <textarea
            value={resourceContent}
            onChange={(e) => setResourceContent(e.target.value)}
            placeholder="Paste study guide or learning resource content..."
            rows={3}
            className="mt-3 w-full rounded-xl border border-white/10 bg-[#080b14] p-3 text-sm text-white outline-none focus:border-blue-500"
          />
          <button
            type="button"
            onClick={handleSaveResource}
            disabled={resourceSaving}
            className="mt-3 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
          >
            {resourceSaving ? "Saving..." : "Save & Index Resource"}
          </button>

          {savedResources.length > 0 && (
            <div className="mt-4 space-y-2 border-t border-white/10 pt-4">
              {savedResources.map((res) => (
                <div
                  key={res.id}
                  className="rounded-xl border border-white/10 bg-[#080b14] p-3 text-xs"
                >
                  <p className="font-semibold text-white">
                    {res.title}{" "}
                    <span className="font-normal text-gray-400">
                      ({res.filename})
                    </span>
                  </p>
                  {res.source_info && (
                    <p className="mt-0.5 text-gray-500">{res.source_info}</p>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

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
