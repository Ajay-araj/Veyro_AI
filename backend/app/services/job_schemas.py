"""Pydantic schemas for Phase 5 Job Discovery and Recommendations."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

from app.schemas import MatchScoreBreakdown, PartialSkillMatch


class JobSearchRequest(BaseModel):
    """Request payload for POST /jobs/search."""

    role: Optional[str] = Field(default=None, max_length=255)
    # "job" leaves internships out, "internship" keeps only internships, "any" both.
    # Unset: internships only if experience_level is intern, otherwise both.
    job_type: Optional[Literal["job", "internship", "any"]] = None
    # Other job titles to search as well (e.g. "customer support" and
    # "translator" for someone with languages); each is one more query per source.
    extra_roles: List[str] = Field(default_factory=list, max_length=2)
    skills: List[str] = Field(default_factory=list)
    location: Optional[str] = Field(default=None, max_length=255)
    work_mode: Optional[str] = Field(default=None, max_length=50)
    experience_level: Optional[str] = Field(default=None, max_length=100)
    resume_id: Optional[int] = None
    resume_text: Optional[str] = Field(default=None, max_length=100000)
    sources: Optional[List[str]] = None
    # Yearly minimum salary in local currency. Only Adzuna can filter on it;
    # jobs from other sources have no salary and are kept.
    min_salary: Optional[int] = Field(default=None, ge=0)
    limit: int = Field(default=10, ge=1, le=100)


_INTERN_TITLE = re.compile(r"\b(interns?|internships?|apprentices?(hip)?)\b", re.I)
_INTERN_TEXT = re.compile(
    r"\b(stipend|internship (duration|period|programme|program)|duration of (the )?internship)\b", re.I
)


def classify_employment(title: str, description: str = "") -> str:
    """'internship' or 'job', from the title (and tell-tale words in the description)."""
    if _INTERN_TITLE.search(title or "") or _INTERN_TEXT.search(description or ""):
        return "internship"
    return "job"


class NormalizedJobListing(BaseModel):
    """Unified job listing schema normalized across permitted job sources."""

    id: Optional[int] = None
    title: str
    company: Optional[str] = None
    location: Optional[str] = None
    work_mode: Optional[str] = None
    experience_requirements: Optional[str] = None
    required_skills: List[str] = Field(default_factory=list)
    description: str
    source_name: str
    source_url: str
    posted_date: Optional[str] = None
    retrieved_at: str
    # Yearly salary range when the source gives one (Adzuna only).
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = None
    # "job" or "internship". Sources that say so set it; otherwise it is worked
    # out from the title and description.
    employment_type: Optional[str] = None

    @model_validator(mode="after")
    def _fill_employment_type(self) -> "NormalizedJobListing":
        if self.employment_type not in ("job", "internship"):
            self.employment_type = classify_employment(self.title, self.description)
        return self


class SourceStatusInfo(BaseModel):
    """Status metadata for a configured or restricted job source."""

    source_name: str
    display_name: str
    status: str  # "ok" | "unavailable" | "search_link_only" | "unconfigured" | "error"
    permitted_api_available: bool
    requires_credentials: bool
    jobs_retrieved: int = 0
    message: str
    search_url: Optional[str] = None


class JobSearchResponse(BaseModel):
    """Response payload for POST /jobs/search."""

    query_summary: Dict[str, Any]
    total_results: int
    jobs: List[NormalizedJobListing] = Field(default_factory=list)
    source_statuses: List[SourceStatusInfo] = Field(default_factory=list)
    search_links: List[SourceStatusInfo] = Field(default_factory=list)


class JobRecommendationsRequest(JobSearchRequest):
    """Request payload for POST /jobs/recommendations."""

    use_ai_matching: bool = True
    # Hide jobs in another field or missing more than one core skill.
    strict_match: bool = True
    # Score each job 1-5 with the AI (in batches) and skip those below min_fit_score.
    fit_scoring: bool = False
    min_fit_score: float = Field(default=4.0, ge=1.0, le=5.0)
    # What the person said about themselves (skills, languages, what they
    # want). Jobs are scored against it, alongside or instead of the resume.
    about_candidate: Optional[str] = Field(default=None, max_length=2000)
    # Listings to leave out (already shown to the person in this chat).
    exclude_urls: List[str] = Field(default_factory=list)
    # Show only jobs that are the kind of work searched for (role, extra_roles).
    require_role_match: bool = False


class JobRecommendationItem(BaseModel):
    """Ranked job recommendation paired with transparent match analysis."""

    job: NormalizedJobListing
    match_score: float
    score_breakdown: MatchScoreBreakdown
    matching_skills: List[str] = Field(default_factory=list)
    missing_skills: List[str] = Field(default_factory=list)
    partially_matching_skills: List[PartialSkillMatch] = Field(default_factory=list)
    recommendation_reason: str
    scoring_method: str
    # 1-5 "worth applying" score, with short reasons per area.
    fit_score: Optional[float] = None
    fit_reasons: Dict[str, str] = Field(default_factory=dict)
    fit_summary: Optional[str] = None
    # The AI's answer to "is this the kind of work searched for?"; None if not asked.
    role_match: Optional[bool] = None


class SkippedJob(BaseModel):
    """A job that was scored but fell below the apply threshold."""

    title: str
    company: Optional[str] = None
    source_url: str
    fit_score: float
    summary: Optional[str] = None


class JobRecommendationsResponse(BaseModel):
    """Response payload for POST /jobs/recommendations."""

    resume_id: Optional[int] = None
    filename: Optional[str] = None
    candidate_skills: List[str] = Field(default_factory=list)
    total_candidates_evaluated: int = 0
    recommendations: List[JobRecommendationItem] = Field(default_factory=list)
    source_statuses: List[SourceStatusInfo] = Field(default_factory=list)
    search_links: List[SourceStatusInfo] = Field(default_factory=list)
    provider: Optional[str] = None
    model: Optional[str] = None
    # Jobs left out, by reason: off_domain, missing_core, no_overlap.
    hidden_counts: Dict[str, int] = Field(default_factory=dict)
    # Listings fetched from the feeds, before any filtering.
    scanned_count: int = 0
    # What was searched for, and how many results this chat had already shown.
    searched_roles: List[str] = Field(default_factory=list)
    searched_location: Optional[str] = None
    already_shown: int = 0
    min_fit_score: Optional[float] = None
    skipped: List[SkippedJob] = Field(default_factory=list)
    # Every other job found, scored, below the main cards (lower scores included).
    more_jobs: List[JobRecommendationItem] = Field(default_factory=list)
    # Sample listings shown in their own section below the real jobs (never mixed in).
    demo_jobs: List[NormalizedJobListing] = Field(default_factory=list)
