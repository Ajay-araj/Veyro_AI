"""Job discovery orchestration, filtering, deduplication, and SQLite persistence."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace as dataclass_replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.client_info import current_client
from app.models import DiscoveredJob, Resume
from app.services.career_tools_common import fetch_memory_context, resolve_resume_input
from app.services.job_schemas import (
    JobSearchRequest,
    JobSearchResponse,
    NormalizedJobListing,
    SourceStatusInfo,
)
from app.services.job_sources import (
    JobSearchCriteria,
    JobSourceAdapter,
    default_job_sources,
    extract_known_skills_from_text,
)

logger = logging.getLogger("veyro.job_discovery")


def _job_max_age_days() -> int:
    try:
        return max(1, int(os.getenv("JOB_MAX_AGE_DAYS", "30")))
    except ValueError:
        return 30


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    """Parse an ISO date/time string from a job source; None if missing or unreadable."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _is_stale(posted_date: Optional[str], cutoff: datetime) -> bool:
    """Return True if a listing was posted before the cutoff. Unknown dates are kept."""
    posted = _parse_iso(posted_date)
    return posted is not None and posted < cutoff


# Their links open the aggregator's own page, not the employer's.
_FALLBACK_SOURCES = ("jooble",)


def _normalize_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def _compute_dedupe_key(title: str, company: Optional[str]) -> str:
    norm_title = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()
    norm_company = re.sub(r"[^a-z0-9]+", " ", (company or "").lower()).strip()
    raw = f"{norm_title}|{norm_company}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


# Indian cities that job boards spell in more than one way. Each set is one place.
_CITY_ALIASES = (
    {"bangalore", "bengaluru", "blr"},
    {"mumbai", "bombay", "navi mumbai"},
    {"chennai", "madras"},
    {"kolkata", "calcutta"},
    {"gurgaon", "gurugram"},
    {"delhi", "new delhi", "ncr", "delhi ncr"},
    {"pune", "poona"},
    {"thiruvananthapuram", "trivandrum"},
    {"kochi", "cochin"},
    {"mysuru", "mysore"},
    {"vadodara", "baroda"},
    {"india", "in", "ind"},
)


def _location_words(text: str) -> str:
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split()) + " "


def location_matches(requested: str, job_location: Optional[str]) -> bool:
    """Return True if a job's location is the requested place, by whole words and aliases.

    "Bangalore" matches "Bengaluru, Karnataka", and a short input such as "in"
    matches only the word "in" (India), not every location containing those letters.
    """
    wanted = " ".join(_location_words(requested).split())
    if not wanted:
        return True
    haystack = _location_words(job_location or "")
    names = {wanted}
    for group in _CITY_ALIASES:
        if wanted in group:
            names |= group
    return any(f" {name} " in haystack for name in names)


def _matches_filters(job: NormalizedJobListing, criteria: JobSearchCriteria) -> bool:
    """Apply consistent filtering for work_mode, location, and experience_level."""
    if criteria.work_mode:
        req_mode = criteria.work_mode.strip().lower()
        if req_mode == "remote" and job.work_mode != "remote":
            return False
        if req_mode in {"onsite", "hybrid"} and job.work_mode == "remote":
            # Only exclude remote if job explicitly declares remote-only
            if "hybrid" not in (job.description or "").lower() and req_mode == "onsite":
                return False

    if criteria.location:
        job_loc = (job.location or "").lower()
        # Allow a whole-word location match, or explicit worldwide/global remote roles
        is_global_remote = job.work_mode == "remote" and any(
            marker in job_loc for marker in ("worldwide", "anywhere", "global")
        )
        if not location_matches(criteria.location, job.location) and not (
            is_global_remote and (criteria.work_mode or "").lower() != "onsite"
        ):
            return False

    if criteria.min_salary:
        # Only listings that state a salary can be ruled out by it.
        best_known = job.salary_max or job.salary_min
        if best_known is not None and best_known < criteria.min_salary:
            return False

    # Jobs vs internships: asking for jobs leaves internships out, and the reverse.
    if criteria.wants_internships():
        if job.employment_type != "internship":
            return False
    elif criteria.job_type == "job" and job.employment_type == "internship":
        return False

    return True


def _record_to_schema(record: DiscoveredJob) -> NormalizedJobListing:
    """Convert a SQLite DiscoveredJob ORM row into NormalizedJobListing."""
    try:
        skills = json.loads(record.required_skills_json or "[]")
        if not isinstance(skills, list):
            skills = []
    except json.JSONDecodeError:
        skills = []

    return NormalizedJobListing(
        id=record.id,
        title=record.title,
        company=record.company,
        location=record.location,
        work_mode=record.work_mode,
        experience_requirements=record.experience_required,
        required_skills=[str(s) for s in skills],
        description=record.description,
        source_name=record.source,
        source_url=record.source_url,
        posted_date=record.posted_at.isoformat() if record.posted_at else None,
        retrieved_at=record.retrieved_at.isoformat(),
        salary_min=record.salary_min,
        salary_max=record.salary_max,
        salary_currency=record.salary_currency,
    )


class JobDiscoveryService:
    """Queries permitted job sources, deduplicates listings, and persists them."""

    def __init__(self, sources: Optional[Sequence[JobSourceAdapter]] = None) -> None:
        self.sources: List[JobSourceAdapter] = (
            list(sources) if sources is not None else default_job_sources()
        )

    def list_sources(self) -> List[SourceStatusInfo]:
        """Return honest status metadata for all configured and restricted sources."""
        return [src.describe_status() for src in self.sources]

    def build_criteria_from_request(
        self,
        db: Session,
        request: JobSearchRequest,
    ) -> Tuple[JobSearchCriteria, Optional[int], Optional[str], Optional[str], List[str]]:
        """Build search criteria from manual preferences and/or an uploaded resume."""
        resume_id: Optional[int] = None
        filename: Optional[str] = None
        resume_text: Optional[str] = None
        resume_skills: List[str] = []

        if request.resume_id is not None or (
            request.resume_text and request.resume_text.strip()
        ):
            resume_id, filename, resume_text = resolve_resume_input(
                db,
                resume_id=request.resume_id,
                resume_text=request.resume_text,
            )
            resume_skills = extract_known_skills_from_text(resume_text)
        elif not (request.role and request.role.strip()) and not request.skills:
            # No manual role/skills and no explicit resume -> check latest uploaded resume
            latest = db.query(Resume).order_by(Resume.id.desc()).first()
            if latest is not None and (latest.extracted_text or "").strip():
                resume_id = latest.id
                filename = latest.filename
                resume_text = latest.extracted_text.strip()
                resume_skills = extract_known_skills_from_text(resume_text)

        merged_skills: List[str] = []
        seen = set()
        for skill in list(request.skills) + resume_skills:
            cleaned = (skill or "").strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                merged_skills.append(cleaned)

        role = request.role.strip() if request.role and request.role.strip() else None
        if not role and not merged_skills:
            # Last check: career memories
            memories = fetch_memory_context(db)
            if memories:
                mem_skills = extract_known_skills_from_text(" ".join(memories))
                merged_skills.extend(mem_skills)

        if not role and not merged_skills:
            raise ValueError(
                "Provide a target job role, skills, or an uploaded resume to search for jobs."
            )

        criteria = JobSearchCriteria(
            role=role,
            skills=merged_skills,
            location=request.location.strip() if request.location and request.location.strip() else None,
            work_mode=request.work_mode.strip().lower()
            if request.work_mode and request.work_mode.strip()
            else None,
            experience_level=request.experience_level.strip()
            if request.experience_level and request.experience_level.strip()
            else None,
            min_salary=request.min_salary,
            limit=request.limit,
            job_type=None if request.job_type in (None, "any") else request.job_type,
        )
        return criteria, resume_id, filename, resume_text, merged_skills

    def _persist_listings(
        self,
        db: Session,
        listings: List[NormalizedJobListing],
    ) -> List[NormalizedJobListing]:
        """Upsert deduplicated listings into discovered_jobs and attach SQLite IDs."""
        persisted: List[NormalizedJobListing] = []
        for item in listings:
            norm_url = item.source_url.strip()
            dedupe_key = _compute_dedupe_key(item.title, item.company)

            existing = (
                db.query(DiscoveredJob)
                .filter(DiscoveredJob.source_url == norm_url)
                .first()
            )
            if existing is None:
                # Same title and company from another job board: keep the
                # listing already stored instead of saving a duplicate.
                same_job = (
                    db.query(DiscoveredJob)
                    .filter(DiscoveredJob.dedupe_key == dedupe_key)
                    .first()
                )
                if same_job is not None:
                    persisted.append(_record_to_schema(same_job))
                    continue
            if existing is not None:
                existing.title = item.title
                existing.company = item.company
                existing.location = item.location
                existing.work_mode = item.work_mode
                existing.experience_required = item.experience_requirements
                existing.required_skills_json = json.dumps(item.required_skills)
                existing.description = item.description
                existing.posted_at = _parse_iso(item.posted_date)
                existing.retrieved_at = _parse_iso(item.retrieved_at) or datetime.now(timezone.utc)
                existing.salary_min = item.salary_min
                existing.salary_max = item.salary_max
                existing.salary_currency = item.salary_currency
                db.commit()
                db.refresh(existing)
                persisted.append(_record_to_schema(existing))
                continue

            record = DiscoveredJob(
                source=item.source_name,
                source_url=norm_url,
                dedupe_key=dedupe_key,
                title=item.title,
                company=item.company,
                location=item.location,
                work_mode=item.work_mode,
                experience_required=item.experience_requirements,
                required_skills_json=json.dumps(item.required_skills),
                description=item.description,
                posted_at=_parse_iso(item.posted_date),
                retrieved_at=_parse_iso(item.retrieved_at) or datetime.now(timezone.utc),
                salary_min=item.salary_min,
                salary_max=item.salary_max,
                salary_currency=item.salary_currency,
            )
            db.add(record)
            db.commit()
            db.refresh(record)
            persisted.append(_record_to_schema(record))

        return persisted

    @staticmethod
    def purge_stale_jobs(db: Session, max_age_days: Optional[int] = None) -> int:
        """Delete stored listings posted (or, if undated, retrieved) too long ago."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days or _job_max_age_days())
        removed = (
            db.query(DiscoveredJob)
            .filter(
                or_(
                    DiscoveredJob.posted_at < cutoff,
                    and_(DiscoveredJob.posted_at.is_(None), DiscoveredJob.retrieved_at < cutoff),
                )
            )
            .delete(synchronize_session=False)
        )
        if removed:
            db.commit()
            logger.info("Removed %d stale job listing(s).", removed)
        return removed

    def search_jobs(
        self,
        db: Session,
        request: JobSearchRequest,
    ) -> Tuple[JobSearchResponse, Optional[int], Optional[str], Optional[str], List[str]]:
        """Query selected sources, filter, deduplicate, persist, and return results."""
        try:
            self.purge_stale_jobs(db)
        except Exception as exc:
            logger.warning("Stale job cleanup skipped (%s).", type(exc).__name__)

        criteria, resume_id, filename, resume_text, candidate_skills = (
            self.build_criteria_from_request(db, request)
        )

        requested_sources = (
            {s.strip().lower() for s in request.sources if s and s.strip()}
            if request.sources
            else None
        )

        raw_listings: List[NormalizedJobListing] = []
        source_statuses: List[SourceStatusInfo] = []
        search_links: List[SourceStatusInfo] = []

        adapters = [
            adapter
            for adapter in self.sources
            if requested_sources is None or adapter.name in requested_sources
        ]

        criteria.client_ip, criteria.client_agent = current_client.get()
        # One search per job title: the main role, then any extra titles.
        role_criteria = [criteria] + [
            dataclass_replace(criteria, role=role.strip())
            for role in request.extra_roles
            if role and role.strip() and role.strip().lower() != (criteria.role or "").lower()
        ][:2]

        def _query(pair):
            adapter, criteria = pair
            try:
                return adapter.search(criteria)
            except Exception as exc:
                logger.warning("Adapter %s failed unexpectedly: %s", adapter.name, type(exc).__name__)
                return [], SourceStatusInfo(
                    source_name=adapter.name,
                    display_name=adapter.display_name,
                    status="error",
                    permitted_api_available=adapter.permitted_api_available,
                    requires_credentials=adapter.requires_credentials,
                    message=f"Source error ({type(exc).__name__}).",
                )

        # Query every source at once: the wait is the slowest source, not the sum.
        # map() keeps the results in source order.
        pairs = [(adapter, c) for c in role_criteria for adapter in adapters]
        with ThreadPoolExecutor(max_workers=max(1, min(len(pairs), 12))) as pool:
            results = list(pool.map(_query, pairs))

        # One status per source, adding up its listings over all the titles.
        merged: Dict[str, SourceStatusInfo] = {}
        for items, status_info in results:
            prev = merged.get(status_info.source_name)
            if prev is None or (prev.status != "ok" and status_info.status == "ok"):
                if prev is not None:
                    status_info.jobs_retrieved += prev.jobs_retrieved
                merged[status_info.source_name] = status_info
            else:
                prev.jobs_retrieved += status_info.jobs_retrieved
            raw_listings.extend(items)
        for status_info in merged.values():
            source_statuses.append(status_info)
            if status_info.status == "search_link_only" and status_info.search_url:
                search_links.append(status_info)

        # Filter + deduplicate
        cutoff = datetime.now(timezone.utc) - timedelta(days=_job_max_age_days())
        filtered = [
            job
            for job in raw_listings
            if _matches_filters(job, criteria) and not _is_stale(job.posted_date, cutoff)
        ]
        # Newest first; listings without a date go last.
        filtered.sort(
            key=lambda job: _parse_iso(job.posted_date) or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
        # Take turns between sources, so one feed with many fresh listings
        # can't fill the whole result and push out the others.
        by_source: Dict[str, List[NormalizedJobListing]] = {}
        for job in filtered:
            by_source.setdefault(job.source_name.split(":")[0], []).append(job)
        # Aggregators whose links open their own page instead of the employer's
        # only fill the list when the other sources run short.
        fallback = [by_source.pop(name) for name in _FALLBACK_SOURCES if name in by_source]
        interleaved: List[NormalizedJobListing] = []
        queues = list(by_source.values())
        while any(queues):
            for queue in queues:
                if queue:
                    interleaved.append(queue.pop(0))
        for queue in fallback:
            interleaved.extend(queue)

        seen_urls = set()
        seen_keys = set()
        unique_listings: List[NormalizedJobListing] = []

        for job in interleaved:
            url_key = _normalize_url(job.source_url)
            title_comp_key = _compute_dedupe_key(job.title, job.company)
            if url_key in seen_urls or title_comp_key in seen_keys:
                continue
            seen_urls.add(url_key)
            seen_keys.add(title_comp_key)
            unique_listings.append(job)
            if len(unique_listings) >= criteria.limit:
                break

        persisted = self._persist_listings(db, unique_listings)

        response = JobSearchResponse(
            query_summary={
                "role": criteria.role,
                "skills": criteria.skills[:10],
                "location": criteria.location,
                "work_mode": criteria.work_mode,
                "experience_level": criteria.experience_level,
                "min_salary": criteria.min_salary,
                "resume_used": resume_id is not None,
            },
            total_results=len(persisted),
            jobs=persisted,
            source_statuses=source_statuses,
            search_links=search_links,
        )
        return response, resume_id, filename, resume_text, candidate_skills

    @staticmethod
    def get_job_by_id(db: Session, job_id: int) -> Optional[NormalizedJobListing]:
        """Retrieve a single persisted DiscoveredJob by SQLite ID."""
        record = db.query(DiscoveredJob).filter(DiscoveredJob.id == job_id).first()
        if record is None:
            return None
        return _record_to_schema(record)
