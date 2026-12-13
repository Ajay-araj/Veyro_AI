"""Validated tool registry and execution wrappers for the Phase 4 Career Agent."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.models import Resume
from app.schemas import SourceReference
from app.services.ai_provider import (
    AIProviderError,
    AIService,
    AllProvidersFailedError,
)
from app.services.career_tools_common import (
    ToolOutputError,
    fetch_memory_context,
    fetch_rag_context,
    resolve_job_description_input,
    resolve_resume_input,
)
from app.services.interview_prep import generate_interview_prep
from app.services.applications import list_applications
from app.services.workspace import get_profile
from app.services.job_analyzer import analyze_job_description
from app.services.core_skills import candidate_domain, domain_of_title, domains_compatible
from app.services.demo_data import demo_jobs_for_search
from app.services.job_discovery import JobDiscoveryService, _record_to_schema
from app.services.job_matcher import match_resume_to_job
from app.services.job_recommender import JobRecommender
from app.services.job_schemas import JobRecommendationsRequest
from app.services.job_sources import extract_known_skills_from_text
from app.services.rag_service import VALID_SOURCE_TYPES
from app.services.resume_analyzer import analyze_resume_structured
from app.services.retrieval_service import RetrievalService
from app.services.roadmap_generator import generate_career_roadmap
from app.services.skill_gap_analyzer import analyze_skill_gaps

logger = logging.getLogger("veyro.agent_tools")


class ResumeAnalysisArgs(BaseModel):
    resume_id: Optional[int] = None


class JobAnalysisArgs(BaseModel):
    job_description_id: Optional[int] = None
    job_description: Optional[str] = None


class JobMatchArgs(BaseModel):
    resume_id: Optional[int] = None
    job_description_id: Optional[int] = None
    job_description: Optional[str] = None


class SkillGapArgs(BaseModel):
    target_role: str = Field(..., min_length=1, max_length=255)
    resume_id: Optional[int] = None
    job_description_id: Optional[int] = None
    job_description: Optional[str] = None


class CareerRoadmapArgs(BaseModel):
    target_role: str = Field(..., min_length=1, max_length=255)
    resume_id: Optional[int] = None
    job_description_id: Optional[int] = None
    job_description: Optional[str] = None
    skill_gaps: Optional[List[str]] = None
    timeline_weeks: int = Field(default=8, ge=2, le=24)


class InterviewPrepArgs(BaseModel):
    resume_id: Optional[int] = None
    job_description_id: Optional[int] = None
    job_description: Optional[str] = None


class SearchKnowledgeArgs(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    source_types: Optional[List[str]] = None
    top_k: int = Field(default=5, ge=1, le=10)


class ListApplicationsArgs(BaseModel):
    status: Optional[Literal["saved", "applied", "interview", "offer", "rejected"]] = None


class DiscoverJobsArgs(BaseModel):
    role: Optional[str] = Field(default=None, max_length=255)
    # Up to 3 job titles to search (role, if given, counts as the first).
    roles: Optional[List[str]] = Field(default=None, max_length=3)
    # "job" (default) leaves internships out; "internship" only internships; "any" both.
    job_type: Literal["job", "internship", "any"] = "job"
    # What the user said about themselves, in their words; jobs are scored on it.
    about_me: Optional[str] = Field(default=None, max_length=2000)
    skills: Optional[List[str]] = None
    location: Optional[str] = Field(default=None, max_length=255)
    work_mode: Optional[str] = Field(default=None, max_length=50)
    experience_level: Optional[str] = Field(default=None, max_length=100)
    resume_id: Optional[int] = None
    match_with_resume: bool = True
    # Yearly, in the job's local currency (INR for India). Monthly figures x 12.
    min_salary: Optional[int] = Field(default=None, ge=0)
    limit: int = Field(default=10, ge=1, le=20)


@dataclass
class AgentToolContext:
    """Shared request-scoped dependencies and defaults for agent tool calls."""

    db: Session
    ai_service: AIService
    retrieval_service: Optional[RetrievalService] = None
    job_discovery_service: Optional[JobDiscoveryService] = None
    default_resume_id: Optional[int] = None
    default_job_description_id: Optional[int] = None
    default_job_description: Optional[str] = None
    use_rag: bool = True
    # Jobs already shown earlier in this chat; a new search skips them.
    exclude_job_urls: List[str] = field(default_factory=list)


@dataclass
class ToolExecutionResult:
    """Normalized outcome of a single registered tool execution."""

    tool_name: str
    arguments: Dict[str, Any]
    success: bool
    data: Optional[Dict[str, Any]] = None
    summary: str = ""
    sources: List[SourceReference] = field(default_factory=list)
    error: Optional[str] = None
    provider_unavailable: bool = False


@dataclass(frozen=True)
class RegisteredTool:
    """Metadata and executor for one registered Career Agent tool."""

    name: str
    description: str
    args_schema: type[BaseModel]
    handler: Callable[[AgentToolContext, BaseModel], Tuple[Dict[str, Any], str, List[SourceReference]]]


def _resolve_resume_with_fallback(
    ctx: AgentToolContext,
    resume_id: Optional[int],
) -> Tuple[Optional[int], Optional[str], str]:
    """Resolve resume text from a stored resume: explicit id, request default, or latest upload.

    Resume text is only ever read from the database. The agent's tool calls are
    written by the LLM, so accepting raw resume text from them would let the
    model analyse a resume it made up.
    """
    eff_id = resume_id if resume_id is not None else ctx.default_resume_id
    if eff_id is None:
        latest = ctx.db.query(Resume).order_by(Resume.id.desc()).first()
        if latest is not None:
            eff_id = latest.id
    return resolve_resume_input(ctx.db, resume_id=eff_id, resume_text=None)


def _resolve_jd_with_fallback(
    ctx: AgentToolContext,
    job_description_id: Optional[int],
    job_description: Optional[str],
) -> Tuple[Optional[int], Optional[str], str]:
    """Resolve job description using explicit args or request defaults."""
    eff_id = (
        job_description_id
        if job_description_id is not None
        else ctx.default_job_description_id
    )
    eff_text = (
        job_description
        if job_description and job_description.strip()
        else ctx.default_job_description
    )
    return resolve_job_description_input(
        ctx.db,
        job_description_id=eff_id,
        job_description=eff_text,
    )


def _run_analyze_resume(
    ctx: AgentToolContext,
    args: ResumeAnalysisArgs,
) -> Tuple[Dict[str, Any], str, List[SourceReference]]:
    rid, fname, rtext = _resolve_resume_with_fallback(ctx, args.resume_id)
    res = analyze_resume_structured(ctx.ai_service, rtext, resume_id=rid, filename=fname)
    summary = (
        f"Analyzed resume '{fname or 'inline'}': {len(res.skills)} skills, "
        f"{len(res.experience)} experience entries, {len(res.projects)} projects."
    )
    return res.model_dump(), summary, []


def _run_analyze_job(
    ctx: AgentToolContext,
    args: JobAnalysisArgs,
) -> Tuple[Dict[str, Any], str, List[SourceReference]]:
    jd_id, _, jd_text = _resolve_jd_with_fallback(
        ctx, args.job_description_id, args.job_description
    )
    res = analyze_job_description(ctx.ai_service, jd_text, job_description_id=jd_id)
    summary = (
        f"Analyzed job '{res.job_title or 'unspecified role'}': "
        f"{len(res.required_skills)} required skills, {len(res.preferred_skills)} preferred skills."
    )
    return res.model_dump(), summary, []


def _run_job_match(
    ctx: AgentToolContext,
    args: JobMatchArgs,
) -> Tuple[Dict[str, Any], str, List[SourceReference]]:
    rid, fname, rtext = _resolve_resume_with_fallback(ctx, args.resume_id)
    jd_id, jd_title, jd_text = _resolve_jd_with_fallback(
        ctx, args.job_description_id, args.job_description
    )
    res = match_resume_to_job(
        ctx.ai_service,
        rtext,
        jd_text,
        resume_id=rid,
        filename=fname,
        job_description_id=jd_id,
        job_title_hint=jd_title,
        retrieval_service=ctx.retrieval_service,
        use_rag=ctx.use_rag,
    )
    summary = (
        f"Matched resume against '{res.job_title or 'target role'}': "
        f"overall score {res.overall_match_score}%, "
        f"{len(res.matching_skills)} matching skills, {len(res.missing_skills)} missing skills."
    )
    return res.model_dump(), summary, list(res.rag_sources)


def _run_skill_gap(
    ctx: AgentToolContext,
    args: SkillGapArgs,
) -> Tuple[Dict[str, Any], str, List[SourceReference]]:
    rid, fname, rtext = _resolve_resume_with_fallback(ctx, args.resume_id)
    jd_text = None
    if (
        args.job_description_id is not None
        or (args.job_description and args.job_description.strip())
        or ctx.default_job_description_id is not None
        or (ctx.default_job_description and ctx.default_job_description.strip())
    ):
        _, _, jd_text = _resolve_jd_with_fallback(
            ctx, args.job_description_id, args.job_description
        )
    memories = fetch_memory_context(ctx.db)
    res = analyze_skill_gaps(
        ctx.ai_service,
        rtext,
        args.target_role,
        resume_id=rid,
        filename=fname,
        job_description_text=jd_text,
        memories=memories,
        retrieval_service=ctx.retrieval_service,
        use_rag=ctx.use_rag,
    )
    summary = (
        f"Skill gap analysis for '{res.target_role}': "
        f"{len(res.existing_skills_from_resume)} resume skills, "
        f"{len(res.missing_skills)} missing skills identified."
    )
    return res.model_dump(), summary, list(res.rag_sources)


def _run_career_roadmap(
    ctx: AgentToolContext,
    args: CareerRoadmapArgs,
) -> Tuple[Dict[str, Any], str, List[SourceReference]]:
    rid, fname, rtext = _resolve_resume_with_fallback(ctx, args.resume_id)
    jd_text = None
    if (
        args.job_description_id is not None
        or (args.job_description and args.job_description.strip())
        or ctx.default_job_description_id is not None
        or (ctx.default_job_description and ctx.default_job_description.strip())
    ):
        _, _, jd_text = _resolve_jd_with_fallback(
            ctx, args.job_description_id, args.job_description
        )
    memories = fetch_memory_context(ctx.db)
    res = generate_career_roadmap(
        ctx.ai_service,
        rtext,
        args.target_role,
        resume_id=rid,
        filename=fname,
        job_description_text=jd_text,
        skill_gaps=args.skill_gaps,
        timeline_weeks=args.timeline_weeks,
        memories=memories,
        retrieval_service=ctx.retrieval_service,
        use_rag=ctx.use_rag,
    )
    summary = (
        f"Generated {res.total_weeks}-week roadmap for '{res.target_role}' "
        f"with {len(res.phases)} learning phase(s)."
    )
    return res.model_dump(), summary, list(res.rag_sources)


def _run_interview_prep(
    ctx: AgentToolContext,
    args: InterviewPrepArgs,
) -> Tuple[Dict[str, Any], str, List[SourceReference]]:
    rid, fname, rtext = _resolve_resume_with_fallback(ctx, args.resume_id)
    jd_id, jd_title, jd_text = _resolve_jd_with_fallback(
        ctx, args.job_description_id, args.job_description
    )
    res = generate_interview_prep(
        ctx.ai_service,
        rtext,
        jd_text,
        resume_id=rid,
        filename=fname,
        job_description_id=jd_id,
        job_title_hint=jd_title,
        retrieval_service=ctx.retrieval_service,
        use_rag=ctx.use_rag,
    )
    total_q = (
        len(res.technical_questions)
        + len(res.hr_questions)
        + len(res.project_and_experience_questions)
        + len(res.concept_questions)
    )
    summary = (
        f"Prepared {total_q} interview questions for '{res.job_title or 'target role'}' "
        f"and {len(res.areas_to_prepare)} preparation area(s)."
    )
    return res.model_dump(), summary, list(res.rag_sources)


def _run_search_knowledge(
    ctx: AgentToolContext,
    args: SearchKnowledgeArgs,
) -> Tuple[Dict[str, Any], str, List[SourceReference]]:
    valid_types = None
    if args.source_types:
        valid_types = [s for s in args.source_types if s in VALID_SOURCE_TYPES]
        if not valid_types:
            raise ValueError(
                f"Invalid source_types. Allowed values: {', '.join(VALID_SOURCE_TYPES)}."
            )

    rag_text, sources = fetch_rag_context(
        ctx.retrieval_service,
        args.query,
        top_k=args.top_k,
        source_types=valid_types,
        active_resume_id=ctx.default_resume_id,
    )
    memories = fetch_memory_context(ctx.db)
    data = {
        "query": args.query,
        "retrieved_text": rag_text or "No matching RAG chunks found.",
        "saved_memories": memories,
        "hits_count": len(sources),
    }
    summary = (
        f"Retrieved {len(sources)} RAG chunk(s) and {len(memories)} saved memory item(s) "
        f"for query '{args.query}'."
    )
    return data, summary, sources


def _experience_for(job_type: str, level: Optional[str]) -> Optional[str]:
    """A saved 'intern' level must not turn a request for jobs into internships."""
    if job_type == "job" and (level or "").strip().lower() in {"intern", "internship"}:
        return None
    return level


SHOWN_JOBS = 10


def _resume_fits(ctx: AgentToolContext, resume_id: Optional[int], titles: List[str]) -> bool:
    """True if any searched title is in the resume's own field.

    A title whose field isn't recognised (hotel, shipping, chef...) counts as
    other work, so those jobs are never judged by the resume's tech skills.
    """
    if resume_id is None:
        return True
    resume = ctx.db.query(Resume).filter(Resume.id == resume_id).first()
    skills = extract_known_skills_from_text(resume.extracted_text or "") if resume else []
    resume_field = candidate_domain(None, skills)
    if resume_field is None:
        return False
    fields = [domain_of_title(title) for title in titles]
    return any(f is not None and domains_compatible(resume_field, f) for f in fields)


def _run_discover_jobs(
    ctx: AgentToolContext,
    args: DiscoverJobsArgs,
) -> Tuple[Dict[str, Any], str, List[SourceReference]]:
    eff_resume_id = args.resume_id if args.resume_id is not None else ctx.default_resume_id
    # The saved profile fills whatever the message didn't say.
    profile = get_profile(ctx.db)
    profile_salary = (
        profile.expected_monthly_salary * 12 if profile.expected_monthly_salary else None
    )
    if eff_resume_id is None and profile.default_resume_id is not None:
        eff_resume_id = profile.default_resume_id
    titles: List[str] = []
    for title in [args.role] + list(args.roles or []):
        cleaned = (title or "").strip()
        if cleaned and cleaned.lower() not in {t.lower() for t in titles}:
            titles.append(cleaned[:255])
    # Work in another field than the resume (a developer asking for hotel jobs):
    # the resume's skills and the profile's expected pay must not filter it out.
    use_resume = args.match_with_resume and (not titles or _resume_fits(ctx, eff_resume_id, titles))
    if titles and not use_resume:
        profile_salary = None
    req = JobRecommendationsRequest(
        role=titles[0] if titles else profile.target_role,
        job_type=args.job_type,
        extra_roles=titles[1:3],
        about_candidate=(args.about_me or "").strip() or None,
        exclude_urls=list(ctx.exclude_job_urls),
        skills=list(args.skills or []),
        location=args.location or profile.location,
        work_mode=args.work_mode or profile.work_mode,
        experience_level=_experience_for(args.job_type, args.experience_level or profile.experience_level),
        resume_id=eff_resume_id if use_resume else None,
        min_salary=args.min_salary or profile_salary,
        limit=args.limit,
        # No per-job AI match (too slow). Instead the AI scores the jobs out of 5
        # in parallel batches, and jobs below 4 are skipped.
        use_ai_matching=False,
        fit_scoring=True,
        # Filtering by the resume's core skills only makes sense when the
        # search is about the resume; otherwise the AI score decides.
        strict_match=use_resume,
        require_role_match=True,
    )
    recommender = JobRecommender(
        discovery_service=ctx.job_discovery_service or JobDiscoveryService()
    )
    rec_resp = recommender.recommend(
        ctx.db,
        req,
        ai_service=ctx.ai_service,
        retrieval_service=ctx.retrieval_service,
    )
    summary = (
        f"Scanned {rec_resp.scanned_count} listing(s); {len(rec_resp.recommendations)} scored "
        f"{req.min_fit_score:g}/5 or higher, {len(rec_resp.skipped)} scored lower and were skipped."
    )
    # Show up to SHOWN_JOBS: the best (4/5+) first, then the closest of the rest.
    # Asking for more later brings new ones (jobs shown before are skipped).
    rec_resp.recommendations = rec_resp.recommendations[:SHOWN_JOBS]
    rec_resp.more_jobs = rec_resp.more_jobs[: max(0, SHOWN_JOBS - len(rec_resp.recommendations))]

    # A few demo jobs, in their own section below the real ones, for trying the apply flow.
    try:
        words = " ".join(filter(None, [req.role, *req.extra_roles, req.about_candidate or "", *req.skills]))
        rec_resp.demo_jobs = [
            _record_to_schema(row)
            for row in demo_jobs_for_search(ctx.db, words, job_type=None if args.job_type == "any" else args.job_type,
                                            roles=[r for r in [req.role, *req.extra_roles] if r])
        ]
    except Exception as exc:  # demo data must never break a real search
        logger.warning("Demo jobs skipped (%s).", type(exc).__name__)
    return rec_resp.model_dump(), summary, []


def _format_salary(job: Dict[str, Any]) -> str:
    low, high = job.get("salary_min"), job.get("salary_max")
    if not low and not high:
        return ""
    currency = job.get("salary_currency") or ""
    if low and high and low != high:
        return f"{currency} {int(low):,}-{int(high):,} a year".strip()
    return f"{currency} {int(low or high):,} a year".strip()


def _run_list_applications(
    ctx: AgentToolContext,
    args: ListApplicationsArgs,
) -> Tuple[Dict[str, Any], str, List[SourceReference]]:
    records = list_applications(ctx.db, args.status)
    items = [
        {
            "id": r.id,
            "title": r.title,
            "company": r.company,
            "status": r.status,
            "source_url": r.source_url,
            "updated_at": r.updated_at.date().isoformat() if r.updated_at else None,
        }
        for r in records[:30]
    ]
    counts: Dict[str, int] = {}
    for r in records:
        counts[r.status] = counts.get(r.status, 0) + 1
    summary = (
        f"{len(records)} tracked application(s): "
        + ", ".join(f"{n} {k}" for k, n in counts.items())
        if records
        else "No applications tracked yet."
    )
    return {"applications": items, "counts": counts}, summary, []


_HIDDEN_LABELS = {
    "off_domain": "in a different field",
    "missing_core": "missing 2 or more core skills",
    "no_overlap": "with no overlap with your skills",
    "not_relevant": "not the kind of work you asked for",
}


def _no_jobs_reply(data: Dict[str, Any]) -> str:
    """An honest reply when nothing matched the work that was searched for."""
    what = data["searched_roles"][0]
    what = what if what.lower().endswith(("job", "jobs")) else f"{what} jobs"
    place = f" in {data['searched_location']}" if data.get("searched_location") else ""
    statuses = data.get("source_statuses") or []
    if statuses and not any(s.get("status") == "ok" for s in statuses):
        return "Sorry, I couldn't reach the job sites just now. Please try again in a minute."
    if data.get("already_shown"):
        return (
            f"Sorry, I have no more new {what}{place} right now. You've already seen the ones I found. "
            "Try a different job title or a wider location."
        )
    reply = (
        f"Sorry, we don't have any {what}{place} right now. I checked the job sites and won't show "
        "you unrelated jobs instead. Try a similar job title or a wider location, or check back in a day or two."
    )
    if data.get("demo_jobs"):
        reply += " The demo listing below is only a sample for trying out the apply steps."
    return reply


def describe_hidden(counts: Dict[str, int]) -> str:
    """One line saying how many jobs were left out and why."""
    parts = [f"{n} {_HIDDEN_LABELS.get(k, k)}" for k, n in counts.items() if n]
    if not parts:
        return ""
    return "Left out " + str(sum(counts.values())) + " job(s): " + "; ".join(parts) + "."


def summarize_job_results(data: Dict[str, Any]) -> str:
    """A short, plain reply for a job search; the jobs themselves are shown as cards."""
    recs = data.get("recommendations") or []
    more = data.get("more_jobs") or []
    scanned = data.get("scanned_count") or 0
    threshold = data.get("min_fit_score") or 4
    shown = len(recs) + len(more)
    listings = f"{scanned} listing{'' if scanned == 1 else 's'}"
    if not shown and data.get("searched_roles"):
        return _no_jobs_reply(data)
    if not shown:
        return (
            f"I scanned {listings} but none fit well enough to show. "
            "Try a wider location, different job titles, or a skill you'd like to use."
        )

    def describe(rec: Dict[str, Any]) -> str:
        job = rec.get("job") or {}
        where = f" at {job['company']}" if job.get("company") else ""
        reason = (rec.get("fit_summary") or "").strip().rstrip(".")
        return f"{job.get('title', 'the first job')}{where}" + (
            f": {reason[0].lower() + reason[1:]}." if reason else "."
        )

    parts = [f"I scanned {listings} and picked {shown} for you."]
    if recs:
        parts.append(
            f"{len(recs)} {'is' if len(recs) == 1 else 'are'} worth applying to ({threshold:g}/5 or more). "
            f"The best match is {describe(recs[0])}"
        )
    else:
        parts.append(f"None scored {threshold:g}/5 or more. The closest is {describe(more[0])}")
    parts.append("Press Apply on a job to send your application, or ask me for more jobs.")
    return " ".join(parts)


def format_job_results(data: Dict[str, Any], *, limit: int = 10) -> str:
    """Render discover_jobs output as a short plain-text list with links.

    Used both as the planner's view of the results (instead of raw JSON, which
    gets cut off before the URLs) and as the answer when the agent runs out of time.
    """
    lines: List[str] = []
    recs = data.get("recommendations") or []
    for idx, rec in enumerate(recs[:limit], start=1):
        job = rec.get("job") or {}
        details = [part for part in (job.get("company"), job.get("location")) if part]
        posted = (job.get("posted_date") or "")[:10]
        if posted:
            details.append(f"posted {posted}")
        salary = _format_salary(job)
        if salary:
            details.append(salary)
        lines.append(
            f"{idx}. [{'Internship' if job.get('employment_type') == 'internship' else 'Job'}] "
            f"{job.get('title', 'Untitled')}"
            + (f" ({', '.join(details)})" if details else "")
            + (
                f": {rec['fit_score']:g}/5. {rec.get('fit_summary') or ''} {job.get('source_url', '')}"
                if rec.get("fit_score") is not None
                else f": {round(rec.get('match_score', 0))}% skill match. {job.get('source_url', '')}"
            )
        )
    if not recs:
        lines.append("No listings matched from the searchable job sources.")
    demo = data.get("demo_jobs") or []
    if demo:
        lines.append(
            f"{len(demo)} DEMO job(s) (sample data, not real openings) are shown in a separate "
            "'Demo jobs' section; do not count or recommend them as real jobs."
        )
    more = data.get("more_jobs") or []
    if more:
        below = sum(1 for j in more if (j.get("fit_score") or 0) < (data.get("min_fit_score") or 4))
        lines.append(
            f"{len(more)} more job(s) are listed under the cards ({below} of them scored below "
            f"{data.get('min_fit_score') or 4:g}/5)."
        )
    skipped = data.get("skipped") or []
    if skipped:
        lines.append(
            f"Skipped {len(skipped)} job(s) scoring below {data.get('min_fit_score') or 4:g}/5: "
            + "; ".join(f"{j.get('title')} ({j.get('fit_score'):g})" for j in skipped[:8])
        )
    hidden_note = describe_hidden(data.get("hidden_counts") or {})
    if hidden_note:
        lines.append(hidden_note)

    links = [
        f"- {link.get('display_name')}: {link.get('search_url')}"
        for link in data.get("search_links") or []
        if link.get("search_url")
    ]
    if links:
        lines.append("Search these sites yourself (they can't be searched automatically):")
        lines.extend(links)

    searched = [
        f"{st.get('display_name')} ({st.get('jobs_retrieved', 0)})"
        if st.get("status") == "ok"
        else f"{st.get('display_name')} ({st.get('status')})"
        for st in data.get("source_statuses") or []
        if st.get("status") != "search_link_only"
    ]
    if searched:
        lines.append("Sources searched: " + ", ".join(searched))
    return "\n".join(lines)


class AgentToolRegistry:
    """Registry of allowed Career Agent tools with schema validation and safe execution."""

    def __init__(self) -> None:
        self._tools: Dict[str, RegisteredTool] = {
            "analyze_resume": RegisteredTool(
                name="analyze_resume",
                description=(
                    "Extract grounded skills, education, experience, projects, certifications, "
                    "strengths, and improvement areas from the user's resume. "
                    "Args: {resume_id?: int}."
                ),
                args_schema=ResumeAnalysisArgs,
                handler=_run_analyze_resume,
            ),
            "analyze_job_description": RegisteredTool(
                name="analyze_job_description",
                description=(
                    "Extract job title, company, required/preferred skills, experience, "
                    "responsibilities, location, work mode, and keywords from a job description. "
                    "Args: {job_description_id?: int, job_description?: str}."
                ),
                args_schema=JobAnalysisArgs,
                handler=_run_analyze_job,
            ),
            "match_resume_to_job": RegisteredTool(
                name="match_resume_to_job",
                description=(
                    "Compare a resume against a job description with transparent weighted scoring, "
                    "matching/partial/missing skills, and evidence. "
                    "Args: {resume_id?: int, job_description_id?: int, job_description?: str}."
                ),
                args_schema=JobMatchArgs,
                handler=_run_job_match,
            ),
            "analyze_skill_gaps": RegisteredTool(
                name="analyze_skill_gaps",
                description=(
                    "Identify missing skills, priorities, and learning directions for a target_role "
                    "comparing resume skills vs job requirements/role expectations. "
                    "Args: {target_role: str (required), resume_id?: int, job_description_id?: int, job_description?: str}."
                ),
                args_schema=SkillGapArgs,
                handler=_run_skill_gap,
            ),
            "generate_career_roadmap": RegisteredTool(
                name="generate_career_roadmap",
                description=(
                    "Build a phased practical learning roadmap with topics, tasks, mini-projects, "
                    "and outcomes using resume skills, skill gaps, and RAG learning resources. "
                    "Args: {target_role: str (required), skill_gaps?: list[str], timeline_weeks?: int (2-24), resume_id?: int, job_description?: str}."
                ),
                args_schema=CareerRoadmapArgs,
                handler=_run_career_roadmap,
            ),
            "prepare_interview": RegisteredTool(
                name="prepare_interview",
                description=(
                    "Generate technical, HR, project/experience, and concept interview questions "
                    "with grounded sample answer guidance based on resume and job description. "
                    "Args: {resume_id?: int, job_description_id?: int, job_description?: str}."
                ),
                args_schema=InterviewPrepArgs,
                handler=_run_interview_prep,
            ),
            "search_knowledge": RegisteredTool(
                name="search_knowledge",
                description=(
                    "Search indexed resumes, saved memories, job descriptions, and career learning "
                    "resources in ChromaDB. Args: {query: str (required), source_types?: list[str], top_k?: int}."
                ),
                args_schema=SearchKnowledgeArgs,
                handler=_run_search_knowledge,
            ),
            "discover_jobs": RegisteredTool(
                name="discover_jobs",
                description=(
                    "Search live job feeds (LinkedIn, Naukri, Indeed and company sites via "
                    "Google for Jobs, plus Adzuna, Jooble, Remotive) and score each job 1-5 for "
                    "the user. roles: up to 3 concrete job titles to search, taken from the "
                    "user's message. about_me: what the user said about themselves (skills, "
                    "languages, strengths, wishes) in their words. match_with_resume: false when "
                    "the request is about other work than the resume shows. "
                    "job_type: 'job' (default, no internships), 'internship', or 'any' for both. "
                    "Args: {role?: str, roles?: list[str], about_me?: str, job_type?: str, skills?: list[str], "
                    "location?: str, work_mode?: str, "
                    "experience_level?: str, resume_id?: int, match_with_resume?: bool, "
                    "min_salary?: int (yearly, local currency; multiply a monthly figure by 12), "
                    "limit?: int}."
                ),
                args_schema=DiscoverJobsArgs,
                handler=_run_discover_jobs,
            ),
            "list_applications": RegisteredTool(
                name="list_applications",
                description=(
                    "List the jobs the user has saved or applied to with Veyro's apply assistant, "
                    "with each one's status. Args: {status?: saved|applied|interview|offer|rejected}."
                ),
                args_schema=ListApplicationsArgs,
                handler=_run_list_applications,
            ),
        }

    def list_tools(self) -> List[Dict[str, str]]:
        """Return metadata descriptions of all registered tools."""
        return [
            {"name": tool.name, "description": tool.description}
            for tool in self._tools.values()
        ]

    def has_tool(self, tool_name: str) -> bool:
        """Return True if tool_name is in the allowlisted registry."""
        return tool_name in self._tools

    def validate_and_normalize(
        self,
        tool_name: str,
        raw_arguments: Any,
    ) -> Tuple[Optional[BaseModel], Dict[str, Any], Optional[str]]:
        """Validate tool name and arguments against the tool's Pydantic schema."""
        tool = self._tools.get(tool_name)
        if tool is None:
            return None, {}, f"Tool '{tool_name}' is not registered."

        if raw_arguments is None:
            args_dict: Dict[str, Any] = {}
        elif isinstance(raw_arguments, dict):
            args_dict = raw_arguments
        else:
            return None, {}, "Tool arguments must be a JSON object."

        try:
            validated = tool.args_schema.model_validate(args_dict)
        except ValidationError as exc:
            return None, args_dict, f"Malformed arguments for '{tool_name}': {exc.errors()[0].get('msg', 'validation failed')}"

        return validated, validated.model_dump(exclude_none=True), None

    def execute(
        self,
        tool_name: str,
        raw_arguments: Any,
        ctx: AgentToolContext,
    ) -> ToolExecutionResult:
        """Validate and safely execute a registered tool without crashing the agent."""
        validated, normalized_dict, err_msg = self.validate_and_normalize(tool_name, raw_arguments)
        if validated is None or err_msg is not None:
            return ToolExecutionResult(
                tool_name=tool_name,
                arguments=normalized_dict,
                success=False,
                error=err_msg,
            )

        tool = self._tools[tool_name]
        try:
            data, summary, sources = tool.handler(ctx, validated)
            return ToolExecutionResult(
                tool_name=tool_name,
                arguments=normalized_dict,
                success=True,
                data=data,
                summary=summary,
                sources=sources,
            )
        except (LookupError, ValueError, ToolOutputError) as exc:
            return ToolExecutionResult(
                tool_name=tool_name,
                arguments=normalized_dict,
                success=False,
                error=str(exc),
            )
        except AllProvidersFailedError as exc:
            return ToolExecutionResult(
                tool_name=tool_name,
                arguments=normalized_dict,
                success=False,
                error=exc.message,
                provider_unavailable=True,
            )
        except AIProviderError as exc:
            return ToolExecutionResult(
                tool_name=tool_name,
                arguments=normalized_dict,
                success=False,
                error=exc.message,
            )
        except Exception as exc:
            return ToolExecutionResult(
                tool_name=tool_name,
                arguments=normalized_dict,
                success=False,
                error=f"Tool '{tool_name}' failed unexpectedly ({type(exc).__name__}).",
            )
