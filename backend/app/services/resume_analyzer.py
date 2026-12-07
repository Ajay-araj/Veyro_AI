"""Tool 1 – AI-powered resume analysis service (legacy text + structured JSON)."""

from __future__ import annotations

from typing import Any, Optional, Union

from google import genai

from app.schemas import StructuredResumeAnalysisResponse
from app.services.ai_provider import AIResponse, AIService, resolve_ai_service
from app.services.career_tools_common import (
    ensure_string_list,
    generate_structured_json,
    optional_clean_str,
)

_RESUME_SYSTEM_PROMPT = (
    "You are VEYRO AI, an expert career coach and technical recruiter. "
    "Analyze the provided resume text strictly based on facts present in the text. "
    "Never invent skills, degrees, certifications, projects, or work experience.\n"
    "Provide structured sections:\n"
    "1. Candidate Summary\n"
    "2. Skills\n"
    "3. Education\n"
    "4. Experience\n"
    "5. Projects\n"
    "6. Certifications (state 'None listed' if absent)\n"
    "7. Key Strengths\n"
    "8. Areas for Improvement\n"
    "Be specific, accurate to the resume text, and concise."
)

_STRUCTURED_RESUME_SYSTEM_PROMPT = (
    "You are VEYRO AI, an expert technical recruiter. Extract structured information from the "
    "resume text and provide grounded feedback.\n"
    "Strict Grounding Rules:\n"
    "- Extract ONLY skills, education, experience, projects, and certifications explicitly present in the resume.\n"
    "- NEVER invent or assume skills, degrees, companies, dates, or certifications.\n"
    "- If a section such as certifications is absent, return an empty list [].\n\n"
    "Return ONLY a JSON object with this exact schema:\n"
    "{\n"
    '  "candidate_summary": "concise factual summary",\n'
    '  "skills": ["..."],\n'
    '  "education": ["..."],\n'
    '  "experience": ["..."],\n'
    '  "projects": ["..."],\n'
    '  "certifications": ["..."],\n'
    '  "strengths": ["..."],\n'
    '  "areas_for_improvement": ["..."]\n'
    "}"
)


def analyze_resume_with_meta(
    ai_service: Union[AIService, genai.Client, Any],
    resume_text: str,
) -> AIResponse:
    """Analyze resume text and return the full AIResponse including provider metadata."""
    if not resume_text or not resume_text.strip():
        raise ValueError("Resume text must not be empty.")

    service = resolve_ai_service(ai_service)
    prompt = f"Please analyze the following resume:\n\n{resume_text.strip()}"
    return service.generate(prompt, system_instruction=_RESUME_SYSTEM_PROMPT)


def analyze_resume(
    client: Union[AIService, genai.Client, Any],
    resume_text: str,
) -> str:
    """Analyze resume text and return formatted analysis text."""
    response = analyze_resume_with_meta(client, resume_text)
    return response.text


def analyze_resume_structured(
    ai_service: Union[AIService, genai.Client, Any],
    resume_text: str,
    *,
    resume_id: Optional[int] = None,
    filename: Optional[str] = None,
) -> StructuredResumeAnalysisResponse:
    """Extract grounded structured sections, strengths, and improvement areas from a resume."""
    cleaned = (resume_text or "").strip()
    if not cleaned:
        raise ValueError("Resume text must not be empty.")

    prompt = f"Analyze this resume and return JSON only:\n\n{cleaned}"
    data, ai_response = generate_structured_json(
        ai_service,
        prompt=prompt,
        system_instruction=_STRUCTURED_RESUME_SYSTEM_PROMPT,
    )

    return StructuredResumeAnalysisResponse(
        resume_id=resume_id,
        filename=filename,
        candidate_summary=optional_clean_str(data.get("candidate_summary"))
        or "Summary unavailable in resume text.",
        skills=ensure_string_list(data.get("skills")),
        education=ensure_string_list(data.get("education")),
        experience=ensure_string_list(data.get("experience")),
        projects=ensure_string_list(data.get("projects")),
        certifications=ensure_string_list(data.get("certifications")),
        strengths=ensure_string_list(data.get("strengths")),
        areas_for_improvement=ensure_string_list(data.get("areas_for_improvement")),
        provider=ai_response.provider,
        model=ai_response.model,
    )
