"""Tool 3 – Transparent Resume-to-Job Matching service."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from app.schemas import (
    JobMatchResponse,
    MatchScoreBreakdown,
    PartialSkillMatch,
)
from app.services.career_tools_common import (
    ensure_string_list,
    fetch_rag_context,
    generate_structured_json,
    optional_clean_str,
    untrusted,
)
from app.services.retrieval_service import RetrievalService

_JOB_MATCH_SYSTEM_PROMPT = (
    "You are VEYRO AI, a strict, evidence-based technical recruiter comparing a candidate's "
    "resume against a job description.\n"
    "Strict Grounding Rules:\n"
    "- Compare ONLY skills, projects, and experience explicitly stated in the resume against "
    "requirements explicitly stated in the job description.\n"
    "- Never invent resume skills or job requirements.\n"
    "- Separate exact/clear skill matches from partial/transferable matches and missing skills.\n\n"
    "Return ONLY a JSON object with this exact schema:\n"
    "{\n"
    '  "job_title": "string or null",\n'
    '  "required_skills_matched": ["required JD skills clearly evidenced in resume"],\n'
    '  "required_skills_partial": [{"skill": "...", "resume_evidence": "...", "reason": "..."}],\n'
    '  "required_skills_missing": ["required JD skills missing from resume"],\n'
    '  "preferred_skills_matched": ["preferred JD skills clearly evidenced in resume"],\n'
    '  "preferred_skills_partial": [{"skill": "...", "resume_evidence": "...", "reason": "..."}],\n'
    '  "preferred_skills_missing": ["preferred JD skills missing from resume"],\n'
    '  "relevant_experience_evidence": ["factual experience bullet or role from resume"],\n'
    '  "relevant_project_evidence": ["factual project from resume supporting this role"],\n'
    '  "experience_alignment": "strong | partial | limited | not_specified",\n'
    '  "explanation": "clear, factual summary of why the candidate matches or does not match"\n'
    "}"
)

NEAR_MATCH_MAX_MISSING = 2

# Common alternative spellings, so "Postgres" in a resume verifies "PostgreSQL".
_SKILL_ALIASES: Dict[str, Tuple[str, ...]] = {
    "javascript": ("js",),
    "typescript": ("ts",),
    "node js": ("nodejs", "node"),
    "react": ("react js", "reactjs"),
    "postgresql": ("postgres",),
    "kubernetes": ("k8s",),
    "machine learning": ("ml",),
    "artificial intelligence": ("ai",),
    "natural language processing": ("nlp",),
    "amazon web services": ("aws",),
    "google cloud platform": ("gcp", "google cloud"),
    "c sharp": ("c#",),
}

_SKILL_STOPWORDS = {
    "and", "or", "with", "of", "in", "on", "for", "the", "a", "an", "to",
    "experience", "knowledge", "skills", "skill", "using", "strong", "basic",
    "familiarity", "understanding", "proficiency", "working", "hands",
}


def _normalize_for_match(text: str) -> str:
    """Lowercase and turn punctuation into spaces, keeping + and # (C++, C#)."""
    return " " + " ".join(re.sub(r"[^a-z0-9+#]+", " ", text.lower()).split()) + " "


def _phrase_in(phrase: str, normalized_text: str) -> bool:
    phrase = " ".join(phrase.split())
    return bool(phrase) and f" {phrase} " in normalized_text


def skill_in_resume(skill: str, normalized_resume: str) -> bool:
    """Return True if a skill name, an alias of it, or all its key words appear in the resume."""
    norm_skill = _normalize_for_match(skill).strip()
    if not norm_skill:
        return False
    candidates = {norm_skill}
    for canonical, aliases in _SKILL_ALIASES.items():
        if norm_skill == canonical or norm_skill in aliases:
            candidates.add(canonical)
            candidates.update(aliases)
    if any(_phrase_in(c, normalized_resume) for c in candidates):
        return True
    words = [w for w in norm_skill.split() if w not in _SKILL_STOPWORDS and len(w) > 1]
    return bool(words) and all(_phrase_in(w, normalized_resume) for w in words)


def _verify_matches(
    matched: List[str],
    partial: List[PartialSkillMatch],
    normalized_resume: str,
) -> Tuple[List[str], List[PartialSkillMatch], List[str]]:
    """Move AI-claimed matches that the resume text doesn't support to partial."""
    verified: List[str] = []
    unverified: List[str] = []
    partial_out = list(partial)
    partial_keys = {p.skill.lower() for p in partial}
    for skill in matched:
        if skill_in_resume(skill, normalized_resume):
            verified.append(skill)
            continue
        unverified.append(skill)
        if skill.lower() not in partial_keys:
            partial_keys.add(skill.lower())
            partial_out.append(
                PartialSkillMatch(
                    skill=skill,
                    resume_evidence="Not found by name in the resume text",
                    reason="The AI listed this as a match, but it could not be verified in the resume.",
                )
            )
    return verified, partial_out, unverified


_ALIGNMENT_SCORES = {
    "strong": 1.0,
    "partial": 0.6,
    "limited": 0.25,
    "not_specified": 0.5,
}


def _parse_partial_matches(raw_items: Any) -> List[PartialSkillMatch]:
    """Normalize partial skill match objects safely."""
    if not isinstance(raw_items, list):
        return []
    parsed: List[PartialSkillMatch] = []
    seen = set()
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        skill = optional_clean_str(entry.get("skill"))
        if not skill or skill.lower() in seen:
            continue
        seen.add(skill.lower())
        parsed.append(
            PartialSkillMatch(
                skill=skill,
                resume_evidence=optional_clean_str(entry.get("resume_evidence"))
                or "Related experience in resume",
                reason=optional_clean_str(entry.get("reason"))
                or "Transferable or adjacent capability",
            )
        )
    return parsed


def _compute_transparent_score(
    *,
    req_matched: List[str],
    req_partial: List[PartialSkillMatch],
    req_missing: List[str],
    pref_matched: List[str],
    pref_partial: List[PartialSkillMatch],
    pref_missing: List[str],
    experience_alignment: str,
    evidence_count: int,
) -> tuple[float, MatchScoreBreakdown]:
    """Compute deterministic, transparent weighted match percentage (0-100)."""
    total_req = len(req_matched) + len(req_partial) + len(req_missing)
    total_pref = len(pref_matched) + len(pref_partial) + len(pref_missing)
    note = ""

    if total_req == 0 and total_pref > 0:
        # The job only lists "preferred" skills; score against those instead.
        req_matched, req_partial, req_missing = pref_matched, pref_partial, pref_missing
        pref_matched, pref_partial, pref_missing = [], [], []
        total_req, total_pref = total_pref, 0
        note = " Preferred skills were scored as required because none were marked required."

    if total_req > 0:
        req_ratio = (len(req_matched) + 0.5 * len(req_partial)) / total_req
    else:
        # No skills could be read from the job description, so there is nothing
        # to match. Scoring this as 50% would rate everyone as a half match.
        req_ratio = 0.0
        note = " No skills were found in the job description, so the skills score is 0."

    if total_pref > 0:
        pref_ratio = (len(pref_matched) + 0.5 * len(pref_partial)) / total_pref
        weights: Dict[str, float] = {
            "required_skills": 0.60,
            "preferred_skills": 0.20,
            "experience_evidence": 0.20,
        }
    else:
        pref_ratio = 0.0
        weights = {
            "required_skills": 0.75,
            "preferred_skills": 0.00,
            "experience_evidence": 0.25,
        }

    exp_ratio = _ALIGNMENT_SCORES.get(experience_alignment.lower(), 0.5)
    if evidence_count == 0 and experience_alignment.lower() != "strong":
        exp_ratio = min(exp_ratio, 0.35)

    overall = 100.0 * (
        weights["required_skills"] * req_ratio
        + weights["preferred_skills"] * pref_ratio
        + weights["experience_evidence"] * exp_ratio
    )
    overall = round(max(0.0, min(100.0, overall)), 1)

    formula = (
        "weighted_sum(required_skills=(matched + 0.5*partial)/total_required, "
        "preferred_skills=(matched + 0.5*partial)/total_preferred, "
        "experience_evidence=alignment_factor)"
    ) + note

    breakdown = MatchScoreBreakdown(
        required_skills_score=round(req_ratio * 100.0, 1),
        preferred_skills_score=round(pref_ratio * 100.0, 1),
        experience_evidence_score=round(exp_ratio * 100.0, 1),
        weights=weights,
        formula=formula,
    )
    return overall, breakdown


def match_resume_to_job(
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
) -> JobMatchResponse:
    """Compare a candidate resume against a job description with transparent scoring."""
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
            clean_jd[:600],
            top_k=4,
            source_types=["resume", "memory"],
            active_resume_id=resume_id,
        )

    prompt_parts = [
        f"Candidate Resume:\n{clean_resume}",
        f"Target Job Description:\n{untrusted(clean_jd)}",
    ]
    if rag_text:
        prompt_parts.append(f"Additional Retrieved Profile Context:\n{untrusted(rag_text)}")
    prompt_parts.append("Compare the candidate against the job description and return JSON only.")

    data, ai_response = generate_structured_json(
        ai_service,
        prompt="\n\n".join(prompt_parts),
        system_instruction=_JOB_MATCH_SYSTEM_PROMPT,
    )

    normalized_resume = _normalize_for_match(clean_resume)

    req_matched, req_partial, req_unverified = _verify_matches(
        ensure_string_list(data.get("required_skills_matched")),
        _parse_partial_matches(data.get("required_skills_partial")),
        normalized_resume,
    )
    req_missing = ensure_string_list(data.get("required_skills_missing"))

    pref_matched, pref_partial, pref_unverified = _verify_matches(
        ensure_string_list(data.get("preferred_skills_matched")),
        _parse_partial_matches(data.get("preferred_skills_partial")),
        normalized_resume,
    )
    pref_missing = ensure_string_list(data.get("preferred_skills_missing"))

    # Combine while preserving deduplication
    matching_skills = ensure_string_list(req_matched + pref_matched)
    missing_skills = ensure_string_list(req_missing + pref_missing)

    partial_seen = set()
    partially_matching: List[PartialSkillMatch] = []
    for item in req_partial + pref_partial:
        key = item.skill.lower()
        if key not in partial_seen:
            partial_seen.add(key)
            partially_matching.append(item)

    exp_evidence = ensure_string_list(data.get("relevant_experience_evidence"))
    proj_evidence = ensure_string_list(data.get("relevant_project_evidence"))
    alignment = optional_clean_str(data.get("experience_alignment")) or "partial"

    overall_score, breakdown = _compute_transparent_score(
        req_matched=req_matched,
        req_partial=req_partial,
        req_missing=req_missing,
        pref_matched=pref_matched,
        pref_partial=pref_partial,
        pref_missing=pref_missing,
        experience_alignment=alignment,
        evidence_count=len(exp_evidence) + len(proj_evidence),
    )

    has_required = bool(req_matched or req_partial or req_missing)
    gap_count = len(req_missing) if has_required else len(pref_missing)
    has_any_skills = has_required or bool(pref_matched or pref_partial or pref_missing)

    return JobMatchResponse(
        near_match=has_any_skills and gap_count <= NEAR_MATCH_MAX_MISSING,
        missing_required_count=gap_count,
        unverified_skills=ensure_string_list(req_unverified + pref_unverified),
        resume_id=resume_id,
        filename=filename,
        job_description_id=job_description_id,
        job_title=optional_clean_str(data.get("job_title")) or job_title_hint,
        overall_match_score=overall_score,
        score_breakdown=breakdown,
        matching_skills=matching_skills,
        missing_skills=missing_skills,
        partially_matching_skills=partially_matching,
        relevant_experience_evidence=exp_evidence,
        relevant_project_evidence=proj_evidence,
        explanation=optional_clean_str(data.get("explanation"))
        or "Match comparison completed based on available resume and job description details.",
        rag_sources=rag_sources,
        provider=ai_response.provider,
        model=ai_response.model,
    )
