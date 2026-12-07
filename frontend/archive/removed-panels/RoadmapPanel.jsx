import { useState } from "react";
import { GraduationCap } from "lucide-react";
import { extractApiError, generateCareerRoadmap } from "../api/veyroApi";
import { LoadingCard, SourceCitations, StatusBanner } from "./StatusBanner";

const STORAGE_KEY = "veyro_roadmap_checked_tasks";

function loadCheckedTasks() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch {
    return {};
  }
}

export default function RoadmapPanel({
  resumes,
  savedJobs,
  selectedResumeId,
  setSelectedResumeId,
  selectedJobId,
  setSelectedJobId,
  onBackToChat,
}) {
  const [targetRole, setTargetRole] = useState("");
  const [skillGapsInput, setSkillGapsInput] = useState("");
  const [timelineWeeks, setTimelineWeeks] = useState(8);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [roadmap, setRoadmap] = useState(null);
  const [checkedTasks, setCheckedTasks] = useState(loadCheckedTasks);

  function toggleTask(taskKey) {
    setCheckedTasks((prev) => {
      const next = { ...prev, [taskKey]: !prev[taskKey] };
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      } catch {
        // Ignore storage quota errors
      }
      return next;
    });
  }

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
    if (!targetRole.trim()) {
      setErrorMsg("Please enter a target job role.");
      return;
    }

    const parsedGaps = skillGapsInput
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

    setLoading(true);
    setRoadmap(null);
    try {
      const data = await generateCareerRoadmap({
        resume_id: effResumeId,
        target_role: targetRole.trim(),
        job_description_id: selectedJobId ? Number(selectedJobId) : null,
        skill_gaps: parsedGaps.length > 0 ? parsedGaps : null,
        timeline_weeks: Number(timelineWeeks),
        use_rag: true,
      });
      setRoadmap(data);
    } catch (error) {
      setErrorMsg(extractApiError(error, "Unable to generate career roadmap."));
    } finally {
      setLoading(false);
    }
  }

  // Count user-marked tasks only for the active roadmap
  let totalTasks = 0;
  let completedCount = 0;
  if (roadmap?.phases) {
    roadmap.phases.forEach((phase) => {
      const items = [
        ...(phase.practical_tasks || []),
        ...(phase.mini_projects || []),
      ];
      items.forEach((_, idx) => {
        totalTasks += 1;
        const key = `${roadmap.target_role}-p${phase.phase_number}-${idx}`;
        if (checkedTasks[key]) completedCount += 1;
      });
    });
  }

  return (
    <section className="flex-1 overflow-y-auto px-4 py-8">
      <div className="mx-auto max-w-4xl">
        <h2 className="mb-2 text-2xl font-bold">Career Roadmap</h2>
        <p className="mb-6 text-sm text-gray-400">
          Generate a practical, week-by-week learning plan grounded in your resume, target role, and RAG study guides.
        </p>

        <StatusBanner
          type="error"
          message={errorMsg}
          onDismiss={() => setErrorMsg("")}
        />

        <div className="mb-6 rounded-2xl border border-white/10 bg-[#111827] p-5">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="lg:col-span-2">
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
                Timeline (Weeks)
              </label>
              <select
                value={timelineWeeks}
                onChange={(e) => setTimelineWeeks(Number(e.target.value))}
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              >
                <option value={4}>4 Weeks</option>
                <option value={6}>6 Weeks</option>
                <option value={8}>8 Weeks</option>
                <option value={12}>12 Weeks</option>
                <option value={16}>16 Weeks</option>
              </select>
            </div>

            <div>
              <label className="mb-1.5 block text-xs text-gray-400">
                Resume
              </label>
              <select
                value={selectedResumeId}
                onChange={(e) => setSelectedResumeId(e.target.value)}
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              >
                <option value="">
                  {resumes[0] ? `Latest (${resumes[0].filename})` : "No resume"}
                </option>
                {resumes.map((r) => (
                  <option key={r.id} value={String(r.id)}>
                    {r.filename}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs text-gray-400">
                Specific Skill Gaps to Prioritize (optional, comma-separated)
              </label>
              <input
                value={skillGapsInput}
                onChange={(e) => setSkillGapsInput(e.target.value)}
                placeholder="e.g. ChromaDB, Kubernetes, PyTorch"
                className="w-full rounded-xl border border-white/10 bg-[#080b14] p-2.5 text-sm text-white outline-none focus:border-blue-500"
              />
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
                <option value="">None</option>
                {savedJobs.map((j) => (
                  <option key={j.id} value={String(j.id)}>
                    {j.title}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <button
            type="button"
            onClick={handleGenerate}
            disabled={loading}
            className="mt-4 inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-500 disabled:bg-gray-600"
          >
            <GraduationCap size={16} />
            {loading ? "Generating Roadmap..." : "Generate Career Roadmap"}
          </button>
        </div>

        {loading && (
          <div className="mb-6">
            <LoadingCard label="Building a realistic phased roadmap from your skills and RAG knowledge..." />
          </div>
        )}

        {roadmap && !loading && (
          <div className="mb-8 space-y-5">
            <div className="rounded-2xl border border-blue-500/30 bg-[#111827] p-5">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h3 className="text-lg font-semibold text-white">
                    {roadmap.target_role} — {roadmap.total_weeks}-Week Roadmap
                  </h3>
                  <p className="mt-1 text-xs text-gray-400">
                    Gaps targeted:{" "}
                    {roadmap.identified_skill_gaps?.join(", ") || "Role-aligned skills"}
                  </p>
                </div>

                {totalTasks > 0 && (
                  <div className="text-right">
                    <span className="rounded-xl border border-white/10 bg-[#080b14] px-3 py-1.5 text-xs text-gray-200">
                      Self-marked progress: {completedCount}/{totalTasks} tasks
                    </span>
                    <p className="mt-1 text-[11px] text-gray-500">
                      Saved locally in this browser
                    </p>
                  </div>
                )}
              </div>

              {totalTasks > 0 && (
                <div className="mt-4 h-2 w-full overflow-hidden rounded-full bg-[#080b14]">
                  <div
                    className="h-full rounded-full bg-blue-500"
                    style={{
                      width: `${Math.round((completedCount / totalTasks) * 100)}%`,
                    }}
                  />
                </div>
              )}
            </div>

            {(roadmap.phases || []).map((phase) => {
              const interactiveItems = [
                ...(phase.practical_tasks || []).map((t) => ({
                  kind: "Task",
                  text: t,
                })),
                ...(phase.mini_projects || []).map((p) => ({
                  kind: "Mini-Project",
                  text: p,
                })),
              ];

              return (
                <div
                  key={phase.phase_number}
                  className="rounded-2xl border border-white/10 bg-[#111827] p-5"
                >
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-white/10 pb-3">
                    <h4 className="text-base font-semibold text-white">
                      Phase {phase.phase_number}: {phase.title}
                    </h4>
                    <span className="rounded-full bg-blue-500/10 px-3 py-1 text-xs font-medium text-blue-300">
                      {phase.duration_weeks} week(s)
                    </span>
                  </div>

                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                    <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
                      <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-blue-400">
                        Learning Goals
                      </p>
                      <ul className="list-disc space-y-1 pl-4 text-xs text-gray-300">
                        {(phase.learning_goals || []).map((g, i) => (
                          <li key={i}>{g}</li>
                        ))}
                      </ul>
                    </div>

                    <div className="rounded-xl border border-white/10 bg-[#080b14] p-4">
                      <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-blue-400">
                        Topics to Study
                      </p>
                      <ul className="list-disc space-y-1 pl-4 text-xs text-gray-300">
                        {(phase.topics_to_study || []).map((t, i) => (
                          <li key={i}>{t}</li>
                        ))}
                      </ul>
                    </div>
                  </div>

                  {interactiveItems.length > 0 && (
                    <div className="mt-4 rounded-xl border border-white/10 bg-[#080b14] p-4">
                      <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-gray-400">
                        Practical Tasks &amp; Mini-Projects (Check off as you complete)
                      </p>
                      <div className="space-y-2">
                        {interactiveItems.map((item, idx) => {
                          const key = `${roadmap.target_role}-p${phase.phase_number}-${idx}`;
                          const isChecked = Boolean(checkedTasks[key]);
                          return (
                            <label
                              key={key}
                              className="flex cursor-pointer items-start gap-2.5 text-xs text-gray-200"
                            >
                              <input
                                type="checkbox"
                                checked={isChecked}
                                onChange={() => toggleTask(key)}
                                className="mt-0.5 rounded border-white/20 bg-[#111827]"
                              />
                              <span
                                className={
                                  isChecked ? "text-gray-500 line-through" : ""
                                }
                              >
                                <span className="font-semibold text-blue-300">
                                  [{item.kind}]
                                </span>{" "}
                                {item.text}
                              </span>
                            </label>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {phase.expected_outcomes?.length > 0 && (
                    <div className="mt-3 rounded-xl border border-green-500/20 bg-green-500/5 p-3">
                      <p className="mb-1 text-xs font-semibold text-green-400">
                        Expected Outcomes
                      </p>
                      <ul className="list-disc space-y-1 pl-4 text-xs text-gray-200">
                        {phase.expected_outcomes.map((o, i) => (
                          <li key={i}>{o}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              );
            })}

            <div className="rounded-2xl border border-white/10 bg-[#111827] p-5">
              <SourceCitations sources={roadmap.rag_sources} />
              {(!roadmap.rag_sources || roadmap.rag_sources.length === 0) && (
                <p className="text-xs text-gray-500">
                  No indexed RAG sources were matched for this query.
                </p>
              )}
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
