import { useEffect, useState } from "react";
import { ExternalLink, Search } from "lucide-react";
import { JobCard, SearchLinkButtons } from "./JobCard";
import {
  extractApiError,
  getJobSources,
  recommendJobs,
  searchJobs,
} from "../api/veyroApi";
import { LoadingCard, StatusBanner } from "./StatusBanner";

export default function JobDiscoveryPanel({
  resumes,
  selectedResumeId,
  setSelectedResumeId,
  onBackToChat,
}) {
  const [role, setRole] = useState("");
  const [skillsInput, setSkillsInput] = useState("");
  const [location, setLocation] = useState("");
  const [workMode, setWorkMode] = useState("");
  const [experienceLevel, setExperienceLevel] = useState("");
  const [minMonthlySalary, setMinMonthlySalary] = useState("");
  const [rankWithResume, setRankWithResume] = useState(true);
  const [sourcesCatalog, setSourcesCatalog] = useState([]);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [resultsMode, setResultsMode] = useState(null); // "recommendations" | "search"
  const [recommendations, setRecommendations] = useState([]);
  const [rawJobs, setRawJobs] = useState([]);
  const [sourceStatuses, setSourceStatuses] = useState([]);
  const [searchLinks, setSearchLinks] = useState([]);
  const [hasSearched, setHasSearched] = useState(false);

  useEffect(() => {
    let active = true;
    getJobSources()
      .then((list) => {
        if (active) setSourcesCatalog(list || []);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  async function handleDiscover() {
    if (loading) return;
    setErrorMsg("");
    setLoading(true);
    setHasSearched(true);

    const parsedSkills = skillsInput
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

    const payload = {
      role: role.trim() || null,
      skills: parsedSkills,
      location: location.trim() || null,
      work_mode: workMode || null,
      experience_level: experienceLevel || null,
      resume_id: selectedResumeId ? Number(selectedResumeId) : null,
      // The API takes a yearly figure; the form asks per month.
      min_salary: Number(minMonthlySalary) > 0 ? Math.round(Number(minMonthlySalary) * 12) : null,
      limit: 10,
    };

    try {
      if (rankWithResume) {
        // Quick skill-overlap ranking; each card can run a detailed AI match.
        // Matching every job with AI up front took over a minute.
        const data = await recommendJobs({ ...payload, use_ai_matching: false });
        setResultsMode("recommendations");
        setRecommendations(data.recommendations || []);
        setRawJobs([]);
        setSourceStatuses(data.source_statuses || []);
        setSearchLinks(data.search_links || []);
      } else {
        const data = await searchJobs(payload);
        setResultsMode("search");
        setRawJobs(data.jobs || []);
        setRecommendations([]);
        setSourceStatuses(data.source_statuses || []);
        setSearchLinks(data.search_links || []);
      }
    } catch (error) {
      setErrorMsg(
        extractApiError(
          error,
          "Unable to search job sources. Provide a role, skills, or select an uploaded resume."
        )
      );
    } finally {
      setLoading(false);
    }
  }

  const displayedStatuses =
    sourceStatuses.length > 0 ? sourceStatuses : sourcesCatalog;

  return (
    <section className="flex-1 overflow-y-auto px-4 py-8">
      <div className="mx-auto max-w-5xl">
        <h2 className="mb-2 text-2xl font-bold">Job Discovery</h2>
        <p className="mb-6 text-sm text-gray-400">
          Search permitted public job feeds and match opportunities against your uploaded resume and preferences.
        </p>

        <StatusBanner
          type="error"
          message={errorMsg}
          onDismiss={() => setErrorMsg("")}
        />

        {/* Search & preference form */}
        <div className="mb-6 rounded-2xl border border-white/10 bg-[#111827] p-5">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs text-gray-400">
                Preferred Role
              </label>
              <input
                value={role}
                onChange={(e) => setRole(e.target.value)}
                placeholder="e.g. Python Developer, AI Engineer"
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs text-gray-400">
                Skills (comma-separated)
              </label>
              <input
                value={skillsInput}
                onChange={(e) => setSkillsInput(e.target.value)}
                placeholder="e.g. Python, FastAPI, React"
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs text-gray-400">
                Preferred Location
              </label>
              <input
                value={location}
                onChange={(e) => setLocation(e.target.value)}
                placeholder="e.g. Bangalore, Worldwide"
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs text-gray-400">
                Minimum salary per month (₹)
              </label>
              <input
                type="number"
                min="0"
                step="1000"
                value={minMonthlySalary}
                onChange={(e) => setMinMonthlySalary(e.target.value)}
                placeholder="e.g. 20000"
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              />
              <p className="mt-1 text-[11px] text-gray-500">
                Only Adzuna lists salaries; jobs without one are still shown.
              </p>
            </div>

            <div>
              <label className="mb-1 block text-xs text-gray-400">Work Mode</label>
              <select
                value={workMode}
                onChange={(e) => setWorkMode(e.target.value)}
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              >
                <option value="">Any work mode</option>
                <option value="remote">Remote</option>
                <option value="hybrid">Hybrid</option>
                <option value="onsite">Onsite</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs text-gray-400">
                Experience Level
              </label>
              <select
                value={experienceLevel}
                onChange={(e) => setExperienceLevel(e.target.value)}
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              >
                <option value="">Any level</option>
                <option value="internship">Internship</option>
                <option value="entry">Entry / Junior</option>
                <option value="mid">Mid-level</option>
                <option value="senior">Senior</option>
              </select>
              {experienceLevel === "internship" && (
                <p className="mt-1 text-[11px] text-gray-500">
                  Shows listings whose title or description contains the word "intern".
                </p>
              )}
            </div>

            <div>
              <label className="mb-1 block text-xs text-gray-400">
                Resume for Matching
              </label>
              <select
                value={selectedResumeId}
                onChange={(e) => setSelectedResumeId(e.target.value)}
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              >
                <option value="">Auto / Latest Resume</option>
                {resumes.map((r) => (
                  <option key={r.id} value={String(r.id)}>
                    {r.filename}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-4">
            <label className="flex items-center gap-2 text-xs text-gray-300">
              <input
                type="checkbox"
                checked={rankWithResume}
                onChange={(e) => setRankWithResume(e.target.checked)}
                className="rounded border-white/20 bg-[#080b14]"
              />
              Rank and score retrieved jobs against my resume
            </label>

            <button
              type="button"
              onClick={handleDiscover}
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
            >
              <Search size={16} />
              {loading ? "Discovering Jobs..." : "Discover Jobs"}
            </button>
          </div>
        </div>

        {/* Source-level availability */}
        {displayedStatuses.length > 0 && (
          <div className="mb-6 rounded-2xl border border-white/10 bg-[#111827] p-5">
            <h3 className="mb-3 text-sm font-semibold text-gray-200">
              Job Source Availability
            </h3>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
              {displayedStatuses.map((src) => (
                <div
                  key={src.source_name}
                  className="rounded-xl border border-white/10 bg-[#080b14] p-3 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-white">
                      {src.display_name}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] ${
                        src.status === "ok"
                          ? "bg-green-500/10 text-green-400"
                          : src.status === "search_link_only"
                            ? "bg-blue-500/10 text-blue-300"
                            : src.status === "unconfigured"
                              ? "bg-yellow-500/10 text-yellow-400"
                              : "bg-red-500/10 text-red-400"
                      }`}
                    >
                      {src.status.replaceAll("_", " ")}
                    </span>
                  </div>
                  <p className="mt-1.5 text-gray-400">{src.message}</p>
                  {src.status === "ok" && hasSearched && (
                    <p className="mt-1 text-blue-400">
                      {src.jobs_retrieved} listing(s) retrieved
                    </p>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Boards without a public search API (LinkedIn, Naukri, Unstop) */}
        {searchLinks.length > 0 && (
          <div className="mb-6">
            <SearchLinkButtons links={searchLinks} />
          </div>
        )}

        {loading && (
          <div className="mb-6">
            <LoadingCard label="Querying permitted job sources and scoring matches..." />
          </div>
        )}

        {/* Retrieved Listings */}
        {!loading && hasSearched && (
          <div className="mb-8 space-y-4">
            {resultsMode === "recommendations" && recommendations.length === 0 && (
              <div className="rounded-2xl border border-white/10 bg-[#111827] p-6 text-center text-sm text-gray-400">
                No matching job listings were found for those filters from the permitted sources. Try broadening your location or work mode, or use the LinkedIn/Naukri search links above.
              </div>
            )}

            {resultsMode === "search" && rawJobs.length === 0 && (
              <div className="rounded-2xl border border-white/10 bg-[#111827] p-6 text-center text-sm text-gray-400">
                No job listings matched your search criteria. Try broadening your filters or opening the LinkedIn/Naukri links above.
              </div>
            )}

            {recommendations.map((rec, idx) => (
              <JobCard
                key={rec.job.id || rec.job.source_url || idx}
                rec={rec}
                resumeId={selectedResumeId}
              />
            ))}

            {rawJobs.map((job, idx) => (
              <div
                key={job.id || job.source_url || idx}
                className="rounded-2xl border border-white/10 bg-[#111827] p-5"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <h4 className="text-base font-semibold text-white">
                      {job.title}
                    </h4>
                    <p className="mt-1 text-xs text-gray-400">
                      {job.company || "Company not listed"}
                      {job.location ? ` · ${job.location}` : ""}
                      {job.work_mode ? ` · ${job.work_mode}` : ""}
                    </p>
                  </div>
                  <span className="rounded-full bg-white/10 px-2.5 py-0.5 text-xs capitalize text-gray-300">
                    {job.source_name}
                  </span>
                </div>

                <p className="mt-3 line-clamp-3 text-sm text-gray-300">
                  {job.description}
                </p>

                {job.required_skills?.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {job.required_skills.slice(0, 10).map((s) => (
                      <span
                        key={s}
                        className="rounded-md border border-white/10 bg-[#080b14] px-2 py-0.5 text-xs text-gray-300"
                      >
                        {s}
                      </span>
                    ))}
                  </div>
                )}

                <div className="mt-4 flex justify-end border-t border-white/10 pt-3">
                  <a
                    href={job.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-blue-500"
                  >
                    View Original Listing
                    <ExternalLink size={12} />
                  </a>
                </div>
              </div>
            ))}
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
