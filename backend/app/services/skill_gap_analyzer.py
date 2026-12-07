"""Tool 4 – Grounded Skill Gap Analysis service."""

from __future__ import annotations

from typing import Any, List, Optional

from app.schemas import SkillGapItem, SkillGapResponse
from app.services.career_tools_common import (
    ensure_string_list,
    fetch_rag_context,
    generate_structured_json,
    optional_clean_str,
    untrusted,
)
from app.services.retrieval_service import RetrievalService

_SKILL_GAP_SYSTEM_PROMPT = (
    "You are VEYRO AI, a grounded career skill-gap analyst.\n"
    "Strict Grounding Rules:\n"
    "1. List ONLY skills explicitly present in the candidate's resume under 'existing_skills_from_resume'.\n"
    "2. List skills found ONLY in saved user memories (if any) under 'existing_skills_from_memories'.\n"
    "3. If a job description is provided, list its stated required skills under 'required_skills_from_job'.\n"
    "4. List additional skills inferred or recommended by AI for the target role under "
    "'ai_inferred_role_skills' so the user can clearly tell resume facts apart from AI suggestions.\n"
    "5. Never claim the candidate already possesses a skill unless it appears in the resume or memories.\n\n"
    "Return ONLY a JSON object with this exact schema:\n"
    "{\n"
    '  "existing_skills_from_resume": ["..."],\n'
    '  "existing_skills_from_memories": ["..."],\n'
    '  "required_skills_from_job": ["..."],\n'
    '  "ai_inferred_role_skills": ["..."],\n'
    '  "missing_skills": [\n'
    "    {\n"
    '      "skill": "string",\n'
    '      "source": "job_description | ai_suggested_for_role",\n'
    '      "priority": "high | medium | low",\n'
    '      "gap_explanation": "why this skill matters and what is missing",\n'
    '      "suggested_learning_direction": "concrete next learning step"\n'
    "    }\n"
    "  ],\n"
    '  "summary": "concise summary of current readiness and top gaps"\n'
    "}"
)

_VALID_PRIORITIES = {"high", "medium", "low"}
_VALID_SOURCES = {"job_description", "ai_suggested_for_role"}


def _parse_gap_items(raw_items: Any) -> List[SkillGapItem]:
    """Normalize skill gap objects safely."""
    if not isinstance(raw_items, list):
        return []
    items: List[SkillGapItem] = []
    seen = set()
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        skill = optional_clean_str(entry.get("skill"))
        if not skill or skill.lower() in seen:
            continue
        seen.add(skill.lower())

        raw_priority = (optional_clean_str(entry.get("priority")) or "medium").lower()
        priority = raw_priority if raw_priority in _VALID_PRIORITIES else "medium"

        raw_source = (optional_clean_str(entry.get("source")) or "ai_suggested_for_role").lower()
        source = raw_source if raw_source in _VALID_SOURCES else "ai_suggested_for_role"

        items.append(
            SkillGapItem(
                skill=skill,
                source=source,
                priority=priority,
                gap_explanation=optional_clean_str(entry.get("gap_explanation"))
                or "Not evidenced in the provided resume.",
                suggested_learning_direction=optional_clean_str(
                    entry.get("suggested_learning_direction")
                )
                or "Study fundamentals and build a practical project using this skill.",
            )
        )
    return items


def analyze_skill_gaps(
    ai_service: Any,
    resume_text: str,
    target_role: str,
    *,
    resume_id: Optional[int] = None,
    filename: Optional[str] = None,
    job_description_text: Optional[str] = None,
    memories: Optional[List[str]] = None,
    retrieval_service: Optional[RetrievalService] = None,
    use_rag: bool = True,
) -> SkillGapResponse:
    """Identify skill gaps for a target role, separating resume facts from AI suggestions."""
    clean_resume = (resume_text or "").strip()
    clean_role = (target_role or "").strip()
    if not clean_resume:
        raise ValueError("Resume text must not be empty.")
    if not clean_role:
        raise ValueError("Target role must not be empty.")

    rag_text = ""
    rag_sources = []
    if use_rag and retrieval_service is not None:
        rag_query = f"{clean_role} skills requirements {(job_description_text or '')[:300]}"
        rag_text, rag_sources = fetch_rag_context(
            retrieval_service,
            rag_query,
            top_k=5,
            source_types=["resume", "memory", "job_description", "learning_resource"],
            active_resume_id=resume_id,
        )

    prompt_parts = [
        f"Target Job Role: {clean_role}",
        f"Candidate Resume:\n{clean_resume}",
    ]
    if job_description_text and job_description_text.strip():
        prompt_parts.append(f"Target Job Description:\n{untrusted(job_description_text.strip())}")
    if memories:
        prompt_parts.append("Saved User Memories:\n" + "\n".join(f"- {m}" for m in memories))
    if rag_text:
        prompt_parts.append(f"Retrieved RAG Knowledge:\n{untrusted(rag_text)}")
    prompt_parts.append("Analyze the skill gaps and return JSON only.")

    data, ai_response = generate_structured_json(
        ai_service,
        prompt="\n\n".join(prompt_parts),
        system_instruction=_SKILL_GAP_SYSTEM_PROMPT,
    )

    return SkillGapResponse(
        resume_id=resume_id,
        filename=filename,
        target_role=clean_role,
        existing_skills_from_resume=ensure_string_list(data.get("existing_skills_from_resume")),
        existing_skills_from_memories=ensure_string_list(data.get("existing_skills_from_memories")),
        required_skills_from_job=ensure_string_list(data.get("required_skills_from_job")),
        ai_inferred_role_skills=ensure_string_list(data.get("ai_inferred_role_skills")),
        missing_skills=_parse_gap_items(data.get("missing_skills")),
        summary=optional_clean_str(data.get("summary"))
        or "Skill gap analysis completed.",
        rag_sources=rag_sources,
        provider=ai_response.provider,
        model=ai_response.model,
    )
