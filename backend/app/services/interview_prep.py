"""Tool 6 – Grounded Interview Preparation service."""

from __future__ import annotations

from typing import Any, List, Optional

from app.schemas import InterviewPrepResponse, InterviewQuestionItem
from app.services.career_tools_common import (
    ensure_string_list,
    fetch_rag_context,
    generate_structured_json,
    optional_clean_str,
    untrusted,
)
from app.services.retrieval_service import RetrievalService

_INTERVIEW_SYSTEM_PROMPT = (
    "You are VEYRO AI, an expert technical interviewer and career coach preparing a candidate "
    "for an upcoming interview based on their resume and a target job description.\n"
    "Strict Grounding Rules:\n"
    "- Base project/experience questions and sample answer guidance strictly on facts in the resume.\n"
    "- NEVER fabricate personal achievements, metrics, leadership roles, or experiences not in the resume.\n"
    "- Whenever a strong answer requires details missing from the resume (such as metrics, scale, or "
    "specific stories), populate 'missing_info_note' telling the candidate what they should provide.\n\n"
    "Return ONLY a JSON object with this exact schema:\n"
    "{\n"
    '  "job_title": "string or null",\n'
    '  "technical_questions": [\n'
    '    {"question": "...", "focus_area": "...", "sample_answer_guidance": "...", "missing_info_note": "string or null"}\n'
    "  ],\n"
    '  "hr_questions": [\n'
    '    {"question": "...", "focus_area": "...", "sample_answer_guidance": "...", "missing_info_note": "string or null"}\n'
    "  ],\n"
    '  "project_and_experience_questions": [\n'
    '    {"question": "...", "focus_area": "...", "sample_answer_guidance": "...", "missing_info_note": "string or null"}\n'
    "  ],\n"
    '  "concept_questions": [\n'
    '    {"question": "...", "focus_area": "...", "sample_answer_guidance": "...", "missing_info_note": "string or null"}\n'
    "  ],\n"
    '  "areas_to_prepare": ["..."]\n'
    "}"
)


def _parse_question_items(raw_items: Any) -> List[InterviewQuestionItem]:
    """Normalize interview question objects safely."""
    if not isinstance(raw_items, list):
        return []
    items: List[InterviewQuestionItem] = []
    seen = set()
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        question = optional_clean_str(entry.get("question"))
        if not question or question.lower() in seen:
            continue
        seen.add(question.lower())

        items.append(
            InterviewQuestionItem(
                question=question,
                focus_area=optional_clean_str(entry.get("focus_area")) or "General",
                sample_answer_guidance=optional_clean_str(entry.get("sample_answer_guidance"))
                or "Structure your response using clear context, actions taken, and outcomes.",
                missing_info_note=optional_clean_str(entry.get("missing_info_note")),
            )
        )
    return items


def generate_interview_prep(
    ai_service: Any,
    resume_text: str,
    job_description_text: str,
    *,
    resume_id: Optional[int] = None,
    filename: Optional[str] = None,
    job_description_id: Optional[int] = None,
    job_title_hint: Optional[str] = None,
    retrieval_service: Optional[RetrievalService] = None,
    use_rag: bool = True,
) -> InterviewPrepResponse:
    """Generate grounded interview questions, sample answer guidance, and prep areas."""
    clean_resume = (resume_text or "").strip()
    clean_jd = (job_description_text or "").strip()
    if not clean_resume:
        raise ValueError("Resume text must not be empty.")
    if not clean_jd:
        raise ValueError("Job description text must not be empty.")

    rag_text = ""
    rag_sources = []
    if use_rag and retrieval_service is not None:
        rag_text, rag_sources = fetch_rag_context(
            retrieval_service,
            clean_jd[:500],
            top_k=4,
            source_types=["resume", "memory", "learning_resource"],
            active_resume_id=resume_id,
        )

    prompt_parts = [
        f"Candidate Resume:\n{clean_resume}",
        f"Target Job Description:\n{untrusted(clean_jd)}",
    ]
    if rag_text:
        prompt_parts.append(f"Retrieved RAG Context:\n{untrusted(rag_text)}")
    prompt_parts.append("Generate grounded interview preparation material and return JSON only.")

    data, ai_response = generate_structured_json(
        ai_service,
        prompt="\n\n".join(prompt_parts),
        system_instruction=_INTERVIEW_SYSTEM_PROMPT,
    )

    return InterviewPrepResponse(
        resume_id=resume_id,
        filename=filename,
        job_description_id=job_description_id,
        job_title=optional_clean_str(data.get("job_title")) or job_title_hint,
        technical_questions=_parse_question_items(data.get("technical_questions")),
        hr_questions=_parse_question_items(data.get("hr_questions")),
        project_and_experience_questions=_parse_question_items(
            data.get("project_and_experience_questions")
        ),
        concept_questions=_parse_question_items(data.get("concept_questions")),
        areas_to_prepare=ensure_string_list(data.get("areas_to_prepare")),
        rag_sources=rag_sources,
        provider=ai_response.provider,
        model=ai_response.model,
    )
