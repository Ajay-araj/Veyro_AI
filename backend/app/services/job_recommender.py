"""Personalized Job Recommendation engine reusing Phase 3 Job Matching."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.schemas import MatchScoreBreakdown
from app.services.ai_provider import (
    AIProviderError,
    AIService,
    AllProvidersFailedError,
)
from app.services.career_tools_common import ToolOutputError
from app.services.core_skills import (
    MAX_MISSING_CORE,
    candidate_domain,
    canonical,
    core_skills_for_job,
    display_name,
    domain_of_title,
    domains_compatible,
    is_core_skill,
)
from app.services.job_discovery import JobDiscoveryService
from app.services.job_matcher import match_resume_to_job
from app.services.fit_scorer import deterministic_fit, score_fit
from app.services.job_schemas import (
    JobRecommendationItem,
    JobRecommendationsRequest,
    JobRecommendationsResponse,
    NormalizedJobListing,
    SkippedJob,
)
from app.services.retrieval_service import RetrievalService
from app.services.role_match import SIMILAR, TITLE, role_relevance, searchable_roles

logger = logging.getLogger("veyro.job_recommender")


def _build_job_text(job: NormalizedJobListing) -> str:
    """Format a normalized job listing into a clean description for matching."""
    lines = [f"Job Title: {job.title}"]
    if job.company:
        lines.append(f"Company: {job.company}")
    if job.location:
        lines.append(f"Location: {job.location}")
    if job.work_mode:
        lines.append(f"Work Mode: {job.work_mode}")
    if job.experience_requirements:
        lines.append(f"Experience Required: {job.experience_requirements}")
    if job.required_skills:
        lines.append("Required Skills: " + ", ".join(job.required_skills))
    lines.append("")
    lines.append(job.description)
    return "\n".join(lines)


def _deterministic_skill_match(
    job: NormalizedJobListing,
    candidate_skills: List[str],
    preferred_role: Optional[str] = None,
) -> JobRecommendationItem:
    """Score a job by how many of its core skills the candidate has, plus title fit."""
    cand_canon = {canonical(s) for s in candidate_skills if s and s.strip()}
    core = core_skills_for_job(job.title, job.description, job.required_skills)

    matching = [s for s in core if canonical(s) in cand_canon]
    missing = [s for s in core if canonical(s) not in cand_canon]

    if core:
        skill_ratio = len(matching) / len(core)
    else:
        haystack = f" {job.title} {job.description} ".lower()
        hits = [display_name(s) for s in candidate_skills if s and s.strip() and is_core_skill(s)
                and re.search(r"(?<![a-z0-9])" + re.escape(canonical(s)) + r"(?![a-z0-9+#])", haystack)]
        matching.extend(dict.fromkeys(hits))
        skill_ratio = min(1.0, len(matching) / max(1, min(5, len(cand_canon)))) if cand_canon else 0.0

    role_ratio = 0.5
    if preferred_role and preferred_role.strip():
        role_tokens = [t.lower() for t in preferred_role.split() if len(t) >= 2]
        title_low = job.title.lower()
        if role_tokens:
            matched_tokens = sum(1 for tok in role_tokens if tok in title_low)
            role_ratio = matched_tokens / len(role_tokens)

    overall = round(max(0.0, min(100.0, (0.75 * skill_ratio + 0.25 * role_ratio) * 100.0)), 1)
    if not cand_canon and preferred_role and preferred_role.strip():
        # No skills to compare: the title decides, up to 3/5 (only the AI,
        # which reads the whole listing, can call a job worth applying to).
        overall = round(role_ratio * 50.0, 1)
    breakdown = MatchScoreBreakdown(
        required_skills_score=round(skill_ratio * 100.0, 1),
        preferred_skills_score=0.0,
        experience_evidence_score=round(role_ratio * 100.0, 1),
        weights={
            "required_skills": 0.75,
            "preferred_skills": 0.00,
            "experience_evidence": 0.25,
        },
        formula="deterministic_overlap(0.75*core_skill_overlap + 0.25*role_title_alignment)",
    )

    if core and not missing:
        reason = f"You have all {len(core)} core skills: {', '.join(core)}."
    elif core:
        reason = (
            f"You have {len(matching)} of {len(core)} core skills"
            + (f" ({', '.join(matching)})" if matching else "")
            + f"; missing: {', '.join(missing)}."
        )
    elif matching:
        reason = f"The listing mentions your skills: {', '.join(matching[:5])}."
    elif not cand_canon and preferred_role and role_ratio > 0:
        reason = f"Matches your search for {preferred_role.strip()}."
    else:
        reason = "The listing names no clear core skills; read the description."

    return JobRecommendationItem(
        job=job,
        match_score=overall,
        score_breakdown=breakdown,
        matching_skills=matching,
        missing_skills=missing,
        partially_matching_skills=[],
        recommendation_reason=reason,
        scoring_method="deterministic_skill_overlap",
    )


def hide_reason(
    item: JobRecommendationItem,
    cand_domain: Optional[str],
    has_candidate_skills: bool,
    preferred_role: Optional[str],
) -> Optional[str]:
    """Why a job should not be recommended, or None to keep it.

    Hidden: jobs in another field (an office-assistant job for a developer),
    jobs missing more than one core skill, and jobs that show no link at all
    to the candidate's skills or target role.
    """
    if not domains_compatible(cand_domain, domain_of_title(item.job.title)):
        return "off_domain"
    if has_candidate_skills and len(item.missing_skills) > MAX_MISSING_CORE:
        return "missing_core"
    if has_candidate_skills and not item.matching_skills:
        role_fit = item.score_breakdown.experience_evidence_score >= 50.0 and bool(
            preferred_role and preferred_role.strip()
        )
        if not role_fit:
            return "no_overlap"
    return None


_HIDE_SUMMARY = {
    "off_domain": "Different field from yours",
    "missing_core": "Missing 2 or more core skills",
    "no_overlap": "No overlap with your skills",
}


def _preferences_text(request: JobRecommendationsRequest) -> str:
    lines = []
    if request.role:
        lines.append(f"Target role: {request.role}")
    if request.location:
        lines.append(f"Location: {request.location}")
    if request.work_mode:
        lines.append(f"Work mode: {request.work_mode}")
    if request.experience_level:
        lines.append(f"Experience level: {request.experience_level}")
    if request.min_salary:
        lines.append(
            f"Expected salary: at least {request.min_salary:,} a year "
            f"(about {request.min_salary // 12:,} a month), local currency"
        )
    if request.about_candidate and request.about_candidate.strip():
        lines.append(f"In their own words: {request.about_candidate.strip()}")
    return "\n".join(lines) or "No stated preferences; judge from the resume."


SEARCH_POOL = 80  # listings fetched per search (all sources and titles together)
MAX_MORE_JOBS = 80


class JobRecommender:
    """Recommends and ranks discovered jobs against a candidate's resume and preferences."""

    def __init__(
        self,
        discovery_service: Optional[JobDiscoveryService] = None,
        *,
        max_ai_evaluations: int = 5,
    ) -> None:
        self.discovery_service = discovery_service or JobDiscoveryService()
        self.max_ai_evaluations = max(1, max_ai_evaluations)

    def recommend(
        self,
        db: Session,
        request: JobRecommendationsRequest,
        *,
        ai_service: Optional[AIService] = None,
        retrieval_service: Optional[RetrievalService] = None,
    ) -> JobRecommendationsResponse:
        """Discover jobs and rank them by transparent resume/skill match."""
        search_resp, resume_id, filename, resume_text, candidate_skills = (
            # Fetch a large pool: every job found is scored and listed.
            self.discovery_service.search_jobs(
                db, request.model_copy(update={"limit": max(request.limit, SEARCH_POOL)})
            )
        )

        excluded = {url.strip().rstrip("/").lower() for url in request.exclude_urls if url}
        jobs = [
            job for job in search_resp.jobs
            if job.source_url.strip().rstrip("/").lower() not in excluded
        ]
        already_shown = len(search_resp.jobs) - len(jobs)
        searched_roles = (
            searchable_roles([request.role or "", *request.extra_roles])
            if request.require_role_match
            else []
        )
        if not jobs:
            return JobRecommendationsResponse(
                searched_roles=searched_roles,
                searched_location=request.location,
                already_shown=already_shown,
                resume_id=resume_id,
                filename=filename,
                candidate_skills=candidate_skills,
                total_candidates_evaluated=0,
                recommendations=[],
                source_statuses=search_resp.source_statuses,
                search_links=search_resp.search_links,
            )

        # Pre-rank deterministically so AI matching evaluates the most promising jobs first
        # With no skills to compare, the closest of the searched titles sets the score.
        titles = [request.role]
        if searched_roles and not candidate_skills:
            titles = searched_roles
        scored = [
            max(
                (_deterministic_skill_match(job, candidate_skills, preferred_role=t) for t in titles),
                key=lambda item: item.match_score,
            )
            for job in jobs
        ]
        hidden: Dict[str, int] = {}
        filtered_out: List[SkippedJob] = []
        if request.strict_match:
            cand_domain = candidate_domain(request.role, candidate_skills)
            has_skills = any(is_core_skill(s) for s in candidate_skills)
            kept = []
            for item in scored:
                why = hide_reason(item, cand_domain, has_skills, request.role)
                if why:
                    hidden[why] = hidden.get(why, 0) + 1
                    filtered_out.append(
                        SkippedJob(
                            title=item.job.title,
                            company=item.job.company,
                            source_url=item.job.source_url,
                            fit_score=min(deterministic_fit(item.match_score), 2.0),
                            summary=_HIDE_SUMMARY.get(why, why)
                            + (f" (missing {', '.join(item.missing_skills)})" if why == "missing_core" else ""),
                        )
                    )
                else:
                    kept.append(item)
            scored = kept
        relevance = {
            id(item): role_relevance(searched_roles, item.job.title, item.job.description)
            if searched_roles
            else TITLE
            for item in scored
        }
        # The title the person asked for is scored before similar titles.
        first_choice = {
            id(item): bool(searched_roles)
            and role_relevance(searched_roles[:1], item.job.title) == TITLE
            for item in scored
        }
        # Jobs titled as searched come first, so the AI scores those first.
        pre_ranked = sorted(
            scored, key=lambda item: (first_choice[id(item)], relevance[id(item)], item.match_score),
            reverse=True,
        )

        recommendations: List[JobRecommendationItem] = []
        used_provider: Optional[str] = None
        used_model: Optional[str] = None

        can_use_ai = (
            request.use_ai_matching
            and ai_service is not None
            and bool(resume_text and resume_text.strip())
        )

        for idx, base_item in enumerate(pre_ranked):
            if can_use_ai and idx < self.max_ai_evaluations:
                job_text = _build_job_text(base_item.job)
                try:
                    match_res = match_resume_to_job(
                        ai_service,
                        resume_text,  # type: ignore[arg-type]
                        job_text,
                        resume_id=resume_id,
                        filename=filename,
                        job_title_hint=base_item.job.title,
                        retrieval_service=retrieval_service,
                        use_rag=False,
                    )
                    used_provider = match_res.provider
                    used_model = match_res.model
                    recommendations.append(
                        JobRecommendationItem(
                            job=base_item.job,
                            match_score=match_res.overall_match_score,
                            score_breakdown=match_res.score_breakdown,
                            matching_skills=match_res.matching_skills,
                            missing_skills=match_res.missing_skills,
                            partially_matching_skills=match_res.partially_matching_skills,
                            recommendation_reason=match_res.explanation,
                            scoring_method="ai_phase3_job_matcher",
                        )
                    )
                    continue
                except (AllProvidersFailedError, AIProviderError, ToolOutputError, ValueError) as exc:
                    logger.warning(
                        "Falling back to deterministic scoring for job '%s': %s",
                        base_item.job.title,
                        type(exc).__name__,
                    )

            recommendations.append(base_item)

        if not searched_roles:
            recommendations.sort(key=lambda item: item.match_score, reverse=True)

        skipped: List[SkippedJob] = []
        if request.fit_scoring and not request.use_ai_matching:
            preferences = _preferences_text(request)
            score_fit(ai_service, resume_text, preferences, recommendations, searched_roles)
            if searched_roles:
                # Feeds pad thin results with unrelated jobs. The AI's answer decides;
                # a job it didn't judge stays only if its title names the work (or,
                # when the AI judged none of them, if it is in the same line of work).
                judged = any(item.role_match is not None for item in recommendations)
                enough = TITLE if judged else SIMILAR
                on_topic = [
                    item for item in recommendations
                    if (item.role_match if item.role_match is not None else relevance[id(item)] >= enough)
                ]
                dropped = len(recommendations) - len(on_topic)
                if dropped:
                    hidden["not_relevant"] = dropped
                recommendations = on_topic
            # Jobs titled as the person asked come before similar ones.
            as_asked = {
                id(item): bool(searched_roles)
                and role_relevance(searched_roles[:1], item.job.title) == TITLE
                for item in recommendations
            }
            recommendations.sort(
                key=lambda item: (as_asked[id(item)], item.fit_score or 0.0, item.match_score),
                reverse=True,
            )
            kept = [r for r in recommendations if (r.fit_score or 0.0) >= request.min_fit_score]
            below = [r for r in recommendations if (r.fit_score or 0.0) < request.min_fit_score]
            # Worth applying beyond the card limit, then the lower scores: all listed.
            more_jobs = kept[request.limit:] + below
            recommendations = kept
        else:
            more_jobs = recommendations[request.limit:]

        return JobRecommendationsResponse(
            resume_id=resume_id,
            filename=filename,
            candidate_skills=candidate_skills,
            total_candidates_evaluated=len(recommendations),
            recommendations=recommendations[: request.limit],
            more_jobs=more_jobs[:MAX_MORE_JOBS],
            source_statuses=search_resp.source_statuses,
            search_links=search_resp.search_links,
            provider=used_provider,
            model=used_model,
            hidden_counts=hidden,
            scanned_count=len(jobs),
            searched_roles=searched_roles,
            searched_location=request.location,
            already_shown=already_shown,
            min_fit_score=request.min_fit_score if request.fit_scoring else None,
            skipped=(skipped + filtered_out)[:40],
        )
