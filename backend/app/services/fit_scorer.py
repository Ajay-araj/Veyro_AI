"""Score jobs out of 5 for one candidate, several jobs per AI call.

Each job gets a 1-5 fit score on four things a recruiter would check: role,
skills, experience level and salary. Jobs are sent in small batches, and the
batches run in parallel, so scoring ~24 jobs takes about as long as one call.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
from typing import Any, Dict, List, Optional, Sequence

from app.services.career_tools_common import generate_structured_json, untrusted
from app.services.job_schemas import JobRecommendationItem

logger = logging.getLogger("veyro.fit_scorer")

BATCH_SIZE = 15
MAX_SCORED = 15
_RESUME_CHARS = 3000
_JOB_CHARS = 500

_SYSTEM_PROMPT = (
    "You are a strict recruiter screening jobs for one candidate. For each job, score how "
    "worth applying it is from 1 to 5 (decimals allowed):\n"
    "5 = strong fit on role, skills, experience and salary; 4 = good fit, worth applying; "
    "3 = partial fit, probably a long shot; 2 = weak fit; 1 = wrong role or level.\n"
    "Judge only from what is given about the candidate (their resume, their own words, or "
    "both) and the job text. When the candidate says what work they want or what they are good "
    "at (for example languages or communication), judge the role against that, not only the "
    "resume; do not penalise a job for needing skills outside the resume if it fits what they "
    "asked for. Experience: penalise jobs asking for far "
    "more years than the resume shows. Salary: if the job states pay below the candidate's "
    "expectation, lower the score; if pay is not stated, say 'not stated' and do not penalise.\n"
    "Return JSON only: {\"scores\": [{\"i\": <job index>, \"score\": <1-5>, "
    "\"role\": \"<5-12 words>\", \"skills\": \"<5-12 words>\", \"experience\": \"<5-12 words>\", "
    "\"salary\": \"<3-10 words>\", \"summary\": \"<one sentence: why apply or not>\"}]}"
)

# Added when the person searched for particular work, in any field.
_ROLE_MATCH_RULE = (
    "\nThe candidate searched for specific work. Also give every job \"match\": true if its "
    "actual duties are that kind of work (close variants and other names for it count), or "
    "false if it is different work that only shares a word. Judge \"match\" from the job alone, "
    "never from the resume."
)


def deterministic_fit(match_score: float) -> float:
    """Map the 0-100 skill-overlap score onto the same 1-5 scale."""
    return round(1.0 + 4.0 * max(0.0, min(100.0, match_score)) / 100.0, 1)


def _job_line(index: int, item: JobRecommendationItem) -> str:
    job = item.job
    salary = ""
    if job.salary_min or job.salary_max:
        salary = f"{job.salary_currency or ''} {job.salary_min or ''}-{job.salary_max or ''} a year".strip()
    parts = [
        f"[{index}] {job.title}",
        f"Company: {job.company or 'not listed'}",
        f"Location: {job.location or 'not listed'}{' (remote)' if job.work_mode == 'remote' else ''}",
        f"Salary: {salary or 'not stated'}",
    ]
    if job.experience_requirements:
        parts.append(f"Experience asked: {job.experience_requirements}")
    if item.matching_skills or item.missing_skills:
        parts.append(
            f"Core skills: has {', '.join(item.matching_skills) or 'none'}; "
            f"missing {', '.join(item.missing_skills) or 'none'}"
        )
    parts.append(f"Description: {(job.description or '')[:_JOB_CHARS]}")
    return "\n".join(parts)


def _score_batch(
    ai_service: Any,
    resume_text: str,
    preferences: str,
    batch: List[JobRecommendationItem],
    searched_roles: Sequence[str] = (),
) -> Dict[int, Dict[str, Any]]:
    jobs_text = "\n\n".join(_job_line(i, item) for i, item in enumerate(batch))
    prompt = (
        f"Candidate resume:\n{resume_text[:_RESUME_CHARS] or '(not used for this search)'}\n\n"
        f"Candidate preferences:\n{preferences}\n\n"
        + (f"Work searched for: {'; '.join(searched_roles)}\n\n" if searched_roles else "")
        +
        f"Jobs:\n{untrusted(jobs_text)}\n\n"
        f"Score all {len(batch)} jobs and return JSON only."
    )
    system = _SYSTEM_PROMPT + (_ROLE_MATCH_RULE if searched_roles else "")
    data, _ = generate_structured_json(ai_service, prompt=prompt, system_instruction=system)
    out: Dict[int, Dict[str, Any]] = {}
    for entry in data.get("scores") or []:
        if not isinstance(entry, dict):
            continue
        try:
            idx = int(entry.get("i"))
            score = float(entry.get("score"))
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(batch):
            entry["score"] = round(max(1.0, min(5.0, score)), 1)
            out[idx] = entry
    return out


def score_fit(
    ai_service: Optional[Any],
    resume_text: Optional[str],
    preferences: str,
    items: List[JobRecommendationItem],
    searched_roles: Sequence[str] = (),
) -> bool:
    """Set fit_score, fit_reasons and fit_summary on each item, in place.

    The top MAX_SCORED items are scored by the AI; the rest, and any batch whose
    AI call fails, get the deterministic score. Returns True if any AI score was used.
    """
    for item in items:
        item.fit_score = deterministic_fit(item.match_score)
        item.fit_summary = item.recommendation_reason
    if ai_service is None or not items:
        return False
    if not (resume_text or "").strip() and not searched_roles and "In their own words:" not in preferences:
        return False  # nothing to judge the candidate by

    top = items[:MAX_SCORED]
    batches = [top[i : i + BATCH_SIZE] for i in range(0, len(top), BATCH_SIZE)]

    def run(batch: List[JobRecommendationItem]) -> Dict[int, Dict[str, Any]]:
        try:
            return _score_batch(ai_service, resume_text or "", preferences, batch, searched_roles)
        except Exception as exc:  # one failed batch keeps its deterministic scores
            logger.warning("Fit scoring batch failed (%s).", type(exc).__name__)
            return {}

    used_ai = False
    with ThreadPoolExecutor(max_workers=len(batches)) as pool:
        for batch, scores in zip(batches, pool.map(run, batches)):
            for idx, entry in scores.items():
                item = batch[idx]
                item.fit_score = entry["score"]
                item.fit_reasons = {
                    key: str(entry[key]).strip()
                    for key in ("role", "skills", "experience", "salary")
                    if entry.get(key)
                }
                item.fit_summary = str(entry.get("summary") or "").strip() or item.recommendation_reason
                item.scoring_method = "ai_fit_score"
                if isinstance(entry.get("match"), bool):
                    item.role_match = entry["match"]
                used_ai = True
    return used_ai
