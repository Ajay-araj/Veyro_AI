"""Tool 2 – Structured Job Description Analysis service."""

from __future__ import annotations

from typing import Any, Optional

from app.schemas import JobAnalysisResponse
from app.services.career_tools_common import (
    ensure_string_list,
    generate_structured_json,
    optional_clean_str,
    untrusted,
)

_JOB_ANALYSIS_SYSTEM_PROMPT = (
    "You are VEYRO AI, an expert technical recruiter. Extract structured requirements from the "
    "provided job description.\n"
    "Strict Grounding Rules:\n"
    "- Extract ONLY information stated in the job description.\n"
    "- Do NOT invent company names, salaries, locations, or requirements.\n"
    "- If a field is not mentioned, return null (for strings) or [] (for lists).\n\n"
    "Return ONLY a JSON object with this exact schema:\n"
    "{\n"
    '  "job_title": "string or null",\n'
    '  "company": "string or null",\n'
    '  "required_skills": ["..."],\n'
    '  "preferred_skills": ["..."],\n'
    '  "educational_qualifications": ["..."],\n'
    '  "required_experience": "string or null",\n'
    '  "responsibilities": ["..."],\n'
    '  "location": "string or null",\n'
    '  "work_mode": "remote | hybrid | onsite | null",\n'
    '  "keywords_and_technologies": ["..."]\n'
    "}"
)


def analyze_job_description(
    ai_service: Any,
    job_description_text: str,
    *,
    job_description_id: Optional[int] = None,
) -> JobAnalysisResponse:
    """Extract structured role details, skills, qualifications, and keywords from a JD."""
    cleaned = (job_description_text or "").strip()
    if not cleaned:
        raise ValueError("Job description text must not be empty.")

    prompt = f"Extract structured details from this job description:\n\n{untrusted(cleaned)}"
    data, ai_response = generate_structured_json(
        ai_service,
        prompt=prompt,
        system_instruction=_JOB_ANALYSIS_SYSTEM_PROMPT,
    )

    return JobAnalysisResponse(
        job_description_id=job_description_id,
        job_title=optional_clean_str(data.get("job_title")),
        company=optional_clean_str(data.get("company")),
        required_skills=ensure_string_list(data.get("required_skills")),
        preferred_skills=ensure_string_list(data.get("preferred_skills")),
        educational_qualifications=ensure_string_list(data.get("educational_qualifications")),
        required_experience=optional_clean_str(data.get("required_experience")),
        responsibilities=ensure_string_list(data.get("responsibilities")),
        location=optional_clean_str(data.get("location")),
        work_mode=optional_clean_str(data.get("work_mode")),
        keywords_and_technologies=ensure_string_list(data.get("keywords_and_technologies")),
        provider=ai_response.provider,
        model=ai_response.model,
    )
