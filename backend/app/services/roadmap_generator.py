"""Tool 5 – Personalized Career Roadmap Generator service."""

from __future__ import annotations

from typing import Any, List, Optional

from app.schemas import CareerRoadmapResponse, RoadmapPhase
from app.services.career_tools_common import (
    ensure_string_list,
    fetch_rag_context,
    generate_structured_json,
    optional_clean_str,
    untrusted,
)
from app.services.retrieval_service import RetrievalService

_ROADMAP_SYSTEM_PROMPT = (
    "You are VEYRO AI, a pragmatic technical career mentor creating a realistic learning roadmap.\n"
    "Rules:\n"
    "- Base the plan on the candidate's actual resume skills, target role, identified gaps, "
    "and retrieved RAG learning knowledge when available.\n"
    "- Fit the total duration within the requested timeline_weeks.\n"
    "- Avoid unrealistic timelines and fluff or unrelated topics.\n"
    "- Each phase must include concrete learning goals, study topics, practical tasks, "
    "mini-projects, and expected outcomes.\n\n"
    "Return ONLY a JSON object with this exact schema:\n"
    "{\n"
    '  "current_skills_from_resume": ["skills evidenced in resume"],\n'
    '  "identified_skill_gaps": ["prioritized gaps to close"],\n'
    '  "phases": [\n'
    "    {\n"
    '      "phase_number": 1,\n'
    '      "title": "Phase title",\n'
    '      "duration_weeks": 2,\n'
    '      "learning_goals": ["..."],\n'
    '      "topics_to_study": ["..."],\n'
    '      "practical_tasks": ["..."],\n'
    '      "mini_projects": ["..."],\n'
    '      "expected_outcomes": ["..."]\n'
    "    }\n"
    "  ]\n"
    "}"
)


def _parse_phases(raw_phases: Any) -> List[RoadmapPhase]:
    """Normalize roadmap phase entries safely."""
    if not isinstance(raw_phases, list):
        return []
    phases: List[RoadmapPhase] = []
    for idx, entry in enumerate(raw_phases, start=1):
        if not isinstance(entry, dict):
            continue
        title = optional_clean_str(entry.get("title")) or f"Phase {idx}"
        raw_num = entry.get("phase_number")
        phase_num = int(raw_num) if isinstance(raw_num, int) and raw_num > 0 else idx
        raw_dur = entry.get("duration_weeks")
        duration = int(raw_dur) if isinstance(raw_dur, int) and raw_dur > 0 else 2

        phases.append(
            RoadmapPhase(
                phase_number=phase_num,
                title=title,
                duration_weeks=duration,
                learning_goals=ensure_string_list(entry.get("learning_goals")),
                topics_to_study=ensure_string_list(entry.get("topics_to_study")),
                practical_tasks=ensure_string_list(entry.get("practical_tasks")),
                mini_projects=ensure_string_list(entry.get("mini_projects")),
                expected_outcomes=ensure_string_list(entry.get("expected_outcomes")),
            )
        )
    return phases


def generate_career_roadmap(
    ai_service: Any,
    resume_text: str,
    target_role: str,
    *,
    resume_id: Optional[int] = None,
    filename: Optional[str] = None,
    job_description_text: Optional[str] = None,
    skill_gaps: Optional[List[str]] = None,
    timeline_weeks: int = 8,
    memories: Optional[List[str]] = None,
    retrieval_service: Optional[RetrievalService] = None,
    use_rag: bool = True,
) -> CareerRoadmapResponse:
    """Generate a practical phased learning roadmap grounded in resume, gaps, and RAG."""
    clean_resume = (resume_text or "").strip()
    clean_role = (target_role or "").strip()
    if not clean_resume:
        raise ValueError("Resume text must not be empty.")
    if not clean_role:
        raise ValueError("Target role must not be empty.")

    bounded_weeks = max(2, min(24, int(timeline_weeks)))

    rag_text = ""
    rag_sources = []
    if use_rag and retrieval_service is not None:
        gap_terms = " ".join(skill_gaps or [])
        rag_query = f"{clean_role} learning roadmap {gap_terms}".strip()
        rag_text, rag_sources = fetch_rag_context(
            retrieval_service,
            rag_query,
            top_k=5,
            source_types=["learning_resource", "job_description", "resume", "memory"],
            active_resume_id=resume_id,
        )

    prompt_parts = [
        f"Target Job Role: {clean_role}",
        f"Target Timeline: {bounded_weeks} weeks",
        f"Candidate Resume:\n{clean_resume}",
    ]
    if skill_gaps:
        cleaned_gaps = [g.strip() for g in skill_gaps if g and g.strip()]
        if cleaned_gaps:
            prompt_parts.append(
                "Identified Skill Gaps to Prioritize:\n"
                + "\n".join(f"- {g}" for g in cleaned_gaps)
            )
    if job_description_text and job_description_text.strip():
        prompt_parts.append(f"Target Job Description:\n{untrusted(job_description_text.strip())}")
    if memories:
        prompt_parts.append("Saved User Memories:\n" + "\n".join(f"- {m}" for m in memories))
    if rag_text:
        prompt_parts.append(f"Retrieved RAG Knowledge & Learning Resources:\n{untrusted(rag_text)}")
    prompt_parts.append("Generate a realistic, focused learning roadmap and return JSON only.")

    data, ai_response = generate_structured_json(
        ai_service,
        prompt="\n\n".join(prompt_parts),
        system_instruction=_ROADMAP_SYSTEM_PROMPT,
    )

    phases = _parse_phases(data.get("phases"))
    total_weeks = sum(p.duration_weeks for p in phases) if phases else bounded_weeks

    return CareerRoadmapResponse(
        resume_id=resume_id,
        filename=filename,
        target_role=clean_role,
        total_weeks=total_weeks,
        current_skills_from_resume=ensure_string_list(data.get("current_skills_from_resume")),
        identified_skill_gaps=ensure_string_list(data.get("identified_skill_gaps"))
        or ensure_string_list(skill_gaps or []),
        phases=phases,
        rag_sources=rag_sources,
        provider=ai_response.provider,
        model=ai_response.model,
    )
