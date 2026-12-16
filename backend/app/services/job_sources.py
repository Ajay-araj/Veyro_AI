"""Permitted job-source adapters and honest search-link fallbacks for Phase 5."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
import html
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, urlencode

import requests

from app.env import env_value

from app.services.job_schemas import NormalizedJobListing, SourceStatusInfo

logger = logging.getLogger("veyro.job_sources")

# Sources are queried in parallel; one slow board shouldn't hold up the rest.
_DEFAULT_TIMEOUT = 8.0
_DEFAULT_CACHE_TTL = 300.0

# Common technical & career skill dictionary for deterministic extraction from texts
KNOWN_SKILLS: Tuple[str, ...] = (
    "Python",
    "Java",
    "JavaScript",
    "TypeScript",
    "C++",
    "C#",
    "Go",
    "Rust",
    "SQL",
    "PostgreSQL",
    "MySQL",
    "MongoDB",
    "SQLite",
    "Redis",
    "FastAPI",
    "Django",
    "Flask",
    "Node.js",
    "Express.js",
    "React",
    "Next.js",
    "Angular",
    "Vue",
    "Tailwind CSS",
    "HTML",
    "CSS",
    "REST",
    "GraphQL",
    "Docker",
    "Kubernetes",
    "AWS",
    "GCP",
    "Azure",
    "Git",
    "Linux",
    "CI/CD",
    "Machine Learning",
    "Deep Learning",
    "NLP",
    "PyTorch",
    "TensorFlow",
    "Scikit-Learn",
    "Pandas",
    "NumPy",
    "RAG",
    "LangChain",
    "ChromaDB",
    "Vector Database",
    "LLM",
    "Microservices",
)

_EXPERIENCE_PATTERN = re.compile(
    r"(\b\d+\s*(?:\+|\-\s*\d+)?\s*(?:years?|yrs?)\s*(?:of\s+)?experience\b"
    r"|\b\d+\+?\s*(?:years?|yrs?)\b)",
    re.IGNORECASE,
)


@dataclass
class JobSearchCriteria:
    """Normalized search parameters passed to job source adapters."""

    role: Optional[str] = None
    skills: List[str] = field(default_factory=list)
    location: Optional[str] = None
    work_mode: Optional[str] = None
    experience_level: Optional[str] = None
    # Yearly minimum, in the source's local currency. Only Adzuna supports it.
    min_salary: Optional[int] = None
    limit: int = 10
    # "job" (no internships), "internship" (only internships), or None for both.
    job_type: Optional[str] = None
    # Who the search is for (Careerjet requires the person's IP and browser).
    client_ip: str = ""
    client_agent: str = ""

    def search_terms(self) -> List[str]:
        """Return ordered unique keywords derived from role and skills."""
        terms: List[str] = []
        seen = set()
        if self.role and self.role.strip():
            for token in [self.role.strip()] + re.split(r"[\s,/|]+", self.role.strip()):
                low = token.lower()
                if len(low) >= 2 and low not in seen:
                    seen.add(low)
                    terms.append(token)
        for skill in self.skills:
            cleaned = (skill or "").strip()
            low = cleaned.lower()
            if cleaned and low not in seen:
                seen.add(low)
                terms.append(cleaned)
        return terms

    def wants_internships(self) -> bool:
        return self.job_type == "internship" or (
            self.job_type is None
            and (self.experience_level or "").strip().lower() in {"intern", "internship"}
        )

    def primary_query_string(self) -> str:
        """Build a concise keyword query string for search APIs and URLs."""
        if self.role and self.role.strip():
            base = self.role.strip()
            if self.wants_internships() and "intern" not in base.lower():
                base = f"{base} internship"
            return base
        # No role: job sites match every word, so "Python Java PostgreSQL SQLite"
        # finds almost nothing. Search for a role built from the top skill instead.
        if self.skills:
            top = self.skills[0].strip()
            if self.experience_level and self.experience_level.strip().lower() in {"intern", "internship"}:
                return f"{top} internship"
            return f"{top} developer"
        return ""


def html_to_text(raw_html: str, max_chars: int = 4000) -> str:
    """Strip HTML tags and normalize whitespace cleanly."""
    if not raw_html:
        return ""
    text = re.sub(r"(?i)<(br|p|div|li|h[1-6]|tr)[^>]*>", "\n", raw_html)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "..."
    return cleaned


def extract_known_skills_from_text(
    text: str,
    extra_tags: Optional[List[str]] = None,
) -> List[str]:
    """Extract verified skill names present in text or API tags without inventing."""
    found: List[str] = []
    seen = set()

    for tag in extra_tags or []:
        cleaned = (tag or "").strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            found.append(cleaned)

    lowered = f" {(text or '').lower()} "
    for skill in KNOWN_SKILLS:
        s_low = skill.lower()
        if s_low in seen:
            continue
        pattern = r"(?<![a-z0-9])" + re.escape(s_low) + r"(?![a-z0-9])"
        if re.search(pattern, lowered):
            seen.add(s_low)
            found.append(skill)

    return found


def extract_experience_hint(text: str) -> Optional[str]:
    """Extract an explicit years-of-experience phrase if present in text."""
    match = _EXPERIENCE_PATTERN.search(text or "")
    if match:
        return match.group(0).strip()
    return None


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobSourceAdapter(ABC):
    """Common interface for permitted job APIs and restricted search-link adapters."""

    name: str
    display_name: str
    permitted_api_available: bool
    requires_credentials: bool

    def is_configured(self) -> bool:
        """Return True if this source can currently be queried."""
        return self.permitted_api_available

    @abstractmethod
    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        """Return honest configuration and permission status for this source."""

    @abstractmethod
    def search(
        self,
        criteria: JobSearchCriteria,
    ) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        """Search this source and return normalized listings plus status info."""


class RemotiveJobSource(JobSourceAdapter):
    """Permitted public remote-jobs API provided by Remotive (remotive.com/api/remote-jobs)."""

    name = "remotive"
    display_name = "Remotive"
    permitted_api_available = True
    requires_credentials = False

    def __init__(
        self,
        *,
        base_url: str = "https://remotive.com/api/remote-jobs",
        timeout: float = _DEFAULT_TIMEOUT,
        session: Optional[requests.Session] = None,
        cache_ttl: float = _DEFAULT_CACHE_TTL,
    ) -> None:
        self.base_url = base_url
        self.timeout = timeout
        self._session = session
        self.cache_ttl = cache_ttl
        self._cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}

    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        return SourceStatusInfo(
            source_name=self.name,
            display_name=self.display_name,
            status="ok",
            permitted_api_available=True,
            requires_credentials=False,
            message="Public Remotive remote jobs API ready (remote roles only).",
        )

    def search(
        self,
        criteria: JobSearchCriteria,
    ) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        # Remotive strictly lists remote roles
        if criteria.work_mode and criteria.work_mode.strip().lower() == "onsite":
            return [], SourceStatusInfo(
                source_name=self.name,
                display_name=self.display_name,
                status="ok",
                permitted_api_available=True,
                requires_credentials=False,
                jobs_retrieved=0,
                message="Skipped Remotive because onsite-only work mode was requested.",
            )

        query_str = criteria.primary_query_string()
        cache_key = query_str.lower()
        now = time.monotonic()

        raw_jobs: Optional[List[Dict[str, Any]]] = None
        cached = self._cache.get(cache_key)
        if cached is not None and (now - cached[0]) < self.cache_ttl:
            raw_jobs = cached[1]

        if raw_jobs is None:
            requester = self._session if self._session is not None else requests
            params: Dict[str, Any] = {"limit": max(criteria.limit * 2, 20)}
            if query_str:
                params["search"] = query_str
            try:
                resp = requester.get(self.base_url, params=params, timeout=self.timeout)
                if resp.status_code >= 400:
                    return [], SourceStatusInfo(
                        source_name=self.name,
                        display_name=self.display_name,
                        status="unavailable",
                        permitted_api_available=True,
                        requires_credentials=False,
                        message=f"Remotive API returned HTTP {resp.status_code}.",
                    )
                payload = resp.json()
                raw_jobs = payload.get("jobs") or []
                if self.cache_ttl > 0:
                    self._cache[cache_key] = (now, raw_jobs)
            except (requests.RequestException, ValueError) as exc:
                logger.warning("Remotive API request failed: %s", type(exc).__name__)
                return [], SourceStatusInfo(
                    source_name=self.name,
                    display_name=self.display_name,
                    status="unavailable",
                    permitted_api_available=True,
                    requires_credentials=False,
                    message=f"Remotive API unavailable ({type(exc).__name__}).",
                )

        retrieved_at = _now_utc_iso()
        listings: List[NormalizedJobListing] = []
        for item in raw_jobs:
            url = (item.get("url") or "").strip()
            title = (item.get("title") or "").strip()
            if not url or not title:
                continue
            plain_desc = html_to_text(item.get("description") or "")
            tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]
            skills = extract_known_skills_from_text(f"{title}\n{plain_desc}", extra_tags=tags)

            listings.append(
                NormalizedJobListing(
                    title=title,
                    company=(item.get("company_name") or "").strip() or None,
                    location=(item.get("candidate_required_location") or "").strip() or "Remote",
                    work_mode="remote",
                    experience_requirements=extract_experience_hint(plain_desc),
                    required_skills=skills,
                    description=plain_desc or title,
                    source_name=self.name,
                    source_url=url,
                    posted_date=(item.get("publication_date") or "").strip() or None,
                    retrieved_at=retrieved_at,
                )
            )

        return listings, SourceStatusInfo(
            source_name=self.name,
            display_name=self.display_name,
            status="ok",
            permitted_api_available=True,
            requires_credentials=False,
            jobs_retrieved=len(listings),
            message=f"Retrieved {len(listings)} listing(s) from Remotive.",
        )


class ArbeitnowJobSource(JobSourceAdapter):
    """Permitted public job board API provided by Arbeitnow (arbeitnow.com/api/job-board-api)."""

    name = "arbeitnow"
    display_name = "Arbeitnow"
    permitted_api_available = True
    requires_credentials = False

    def __init__(
        self,
        *,
        base_url: str = "https://www.arbeitnow.com/api/job-board-api",
        timeout: float = _DEFAULT_TIMEOUT,
        session: Optional[requests.Session] = None,
        cache_ttl: float = _DEFAULT_CACHE_TTL,
    ) -> None:
        self.base_url = base_url
        self.timeout = timeout
        self._session = session
        self.cache_ttl = cache_ttl
        self._cached_at: float = 0.0
        self._cached_items: Optional[List[Dict[str, Any]]] = None

    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        return SourceStatusInfo(
            source_name=self.name,
            display_name=self.display_name,
            status="ok",
            permitted_api_available=True,
            requires_credentials=False,
            message="Public Arbeitnow job board API ready.",
        )

    def search(
        self,
        criteria: JobSearchCriteria,
    ) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        now = time.monotonic()
        raw_jobs = self._cached_items
        if raw_jobs is None or (now - self._cached_at) >= self.cache_ttl:
            requester = self._session if self._session is not None else requests
            try:
                resp = requester.get(self.base_url, timeout=self.timeout)
                if resp.status_code >= 400:
                    return [], SourceStatusInfo(
                        source_name=self.name,
                        display_name=self.display_name,
                        status="unavailable",
                        permitted_api_available=True,
                        requires_credentials=False,
                        message=f"Arbeitnow API returned HTTP {resp.status_code}.",
                    )
                payload = resp.json()
                raw_jobs = payload.get("data") or []
                if self.cache_ttl > 0:
                    self._cached_items = raw_jobs
                    self._cached_at = now
            except (requests.RequestException, ValueError) as exc:
                logger.warning("Arbeitnow API request failed: %s", type(exc).__name__)
                return [], SourceStatusInfo(
                    source_name=self.name,
                    display_name=self.display_name,
                    status="unavailable",
                    permitted_api_available=True,
                    requires_credentials=False,
                    message=f"Arbeitnow API unavailable ({type(exc).__name__}).",
                )

        terms = [t.lower() for t in criteria.search_terms()]
        retrieved_at = _now_utc_iso()
        listings: List[NormalizedJobListing] = []

        for item in raw_jobs:
            url = (item.get("url") or "").strip()
            title = (item.get("title") or "").strip()
            if not url or not title:
                continue

            plain_desc = html_to_text(item.get("description") or "")
            tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]
            searchable = f"{title} {plain_desc} {' '.join(tags)}".lower()

            if terms and not any(term in searchable for term in terms):
                continue

            is_remote = bool(item.get("remote"))
            work_mode = "remote" if is_remote else "onsite"
            raw_ts = item.get("created_at")
            posted_date = None
            if isinstance(raw_ts, (int, float)) and raw_ts > 0:
                posted_date = datetime.fromtimestamp(raw_ts, tz=timezone.utc).isoformat()

            skills = extract_known_skills_from_text(f"{title}\n{plain_desc}", extra_tags=tags)
            listings.append(
                NormalizedJobListing(
                    title=title,
                    company=(item.get("company_name") or "").strip() or None,
                    location=(item.get("location") or "").strip() or None,
                    work_mode=work_mode,
                    experience_requirements=extract_experience_hint(plain_desc),
                    required_skills=skills,
                    description=plain_desc or title,
                    source_name=self.name,
                    source_url=url,
                    posted_date=posted_date,
                    retrieved_at=retrieved_at,
                )
            )

        return listings, SourceStatusInfo(
            source_name=self.name,
            display_name=self.display_name,
            status="ok",
            permitted_api_available=True,
            requires_credentials=False,
            jobs_retrieved=len(listings),
            message=f"Retrieved {len(listings)} matching listing(s) from Arbeitnow.",
        )


# Adzuna reports yearly salaries in the country's own currency.
_ADZUNA_CURRENCY = {
    "in": "INR", "gb": "GBP", "us": "USD", "ca": "CAD", "au": "AUD", "de": "EUR",
    "fr": "EUR", "nl": "EUR", "it": "EUR", "es": "EUR", "at": "EUR", "be": "EUR",
    "sg": "SGD", "nz": "NZD", "za": "ZAR", "br": "BRL", "mx": "MXN", "pl": "PLN",
    "ch": "CHF",
}


def _as_amount(value: Any) -> Optional[int]:
    try:
        amount = int(float(value))
    except (TypeError, ValueError):
        return None
    return amount if amount > 0 else None


class AdzunaJobSource(JobSourceAdapter):
    """Optional credentialed Adzuna Jobs API (requires ADZUNA_APP_ID and ADZUNA_APP_KEY)."""

    name = "adzuna"
    display_name = "Adzuna"
    permitted_api_available = True
    requires_credentials = True

    def __init__(
        self,
        *,
        app_id: Optional[str] = None,
        app_key: Optional[str] = None,
        country: Optional[str] = None,
        timeout: float = _DEFAULT_TIMEOUT,
        session: Optional[requests.Session] = None,
    ) -> None:
        self._app_id = app_id
        self._app_key = app_key
        self.country = (
            country if country is not None else os.getenv("ADZUNA_COUNTRY", "in")
        ).strip().lower() or "in"
        self.timeout = timeout
        self._session = session

    @property
    def app_id(self) -> str:
        return (self._app_id if self._app_id is not None else env_value("ADZUNA_APP_ID")).strip()

    @property
    def app_key(self) -> str:
        return (self._app_key if self._app_key is not None else env_value("ADZUNA_APP_KEY")).strip()

    def is_configured(self) -> bool:
        return bool(self.app_id and self.app_key)

    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        if not self.is_configured():
            return SourceStatusInfo(
                source_name=self.name,
                display_name=self.display_name,
                status="unconfigured",
                permitted_api_available=True,
                requires_credentials=True,
                message="Adzuna API credentials (ADZUNA_APP_ID, ADZUNA_APP_KEY) are not configured.",
            )
        return SourceStatusInfo(
            source_name=self.name,
            display_name=self.display_name,
            status="ok",
            permitted_api_available=True,
            requires_credentials=True,
            message=f"Adzuna API configured for country='{self.country}'.",
        )

    def search(
        self,
        criteria: JobSearchCriteria,
    ) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        if not self.is_configured():
            return [], self.describe_status(criteria)

        url = f"https://api.adzuna.com/v1/api/jobs/{self.country}/search/1"
        params: Dict[str, Any] = {
            "app_id": self.app_id,
            "app_key": self.app_key,
            "results_per_page": min(max(criteria.limit, 10), 50),  # Adzuna allows up to 50
            "what": criteria.primary_query_string() or "software",
        }
        if criteria.location:
            params["where"] = criteria.location
        if criteria.min_salary:
            params["salary_min"] = int(criteria.min_salary)

        requester = self._session if self._session is not None else requests
        try:
            resp = requester.get(url, params=params, timeout=self.timeout)
            if resp.status_code >= 400:
                return [], SourceStatusInfo(
                    source_name=self.name,
                    display_name=self.display_name,
                    status="unavailable",
                    permitted_api_available=True,
                    requires_credentials=True,
                    message=f"Adzuna API returned HTTP {resp.status_code}.",
                )
            payload = resp.json()
            raw_jobs = payload.get("results") or []
        except (requests.RequestException, ValueError) as exc:
            logger.warning("Adzuna API request failed: %s", type(exc).__name__)
            return [], SourceStatusInfo(
                source_name=self.name,
                display_name=self.display_name,
                status="unavailable",
                permitted_api_available=True,
                requires_credentials=True,
                message=f"Adzuna API unavailable ({type(exc).__name__}).",
            )

        retrieved_at = _now_utc_iso()
        listings: List[NormalizedJobListing] = []
        for item in raw_jobs:
            redirect_url = (item.get("redirect_url") or "").strip()
            title = html_to_text(item.get("title") or "", max_chars=255)
            if not redirect_url or not title:
                continue

            desc = html_to_text(item.get("description") or "")
            company_obj = item.get("company") or {}
            loc_obj = item.get("location") or {}
            loc_name = (
                loc_obj.get("display_name") if isinstance(loc_obj, dict) else None
            )
            # display_name is often just the city ("Bengaluru, Karnataka"); add the
            # country from "area" so a search for "India" still matches.
            area = loc_obj.get("area") if isinstance(loc_obj, dict) else None
            if isinstance(area, list) and area and isinstance(area[0], str):
                country_name = area[0].strip()
                if country_name and country_name.lower() not in (loc_name or "").lower():
                    loc_name = f"{loc_name}, {country_name}" if loc_name else country_name
            company_name = (
                company_obj.get("display_name") if isinstance(company_obj, dict) else None
            )
            work_mode = "remote" if "remote" in f"{title} {desc}".lower() else None

            listings.append(
                NormalizedJobListing(
                    title=title,
                    company=company_name,
                    location=loc_name,
                    work_mode=work_mode,
                    experience_requirements=extract_experience_hint(desc),
                    required_skills=extract_known_skills_from_text(f"{title}\n{desc}"),
                    description=desc or title,
                    source_name=self.name,
                    source_url=redirect_url,
                    posted_date=(item.get("created") or "").strip() or None,
                    retrieved_at=retrieved_at,
                    salary_min=_as_amount(item.get("salary_min")),
                    salary_max=_as_amount(item.get("salary_max")),
                    salary_currency=_ADZUNA_CURRENCY.get(self.country),
                )
            )

        return listings, SourceStatusInfo(
            source_name=self.name,
            display_name=self.display_name,
            status="ok",
            permitted_api_available=True,
            requires_credentials=True,
            jobs_retrieved=len(listings),
            message=f"Retrieved {len(listings)} listing(s) from Adzuna.",
        )


class LinkedInJobSource(JobSourceAdapter):
    """Search-link adapter for LinkedIn Jobs (no open public search API; scraping prohibited)."""

    name = "linkedin"
    display_name = "LinkedIn Jobs"
    permitted_api_available = False
    requires_credentials = True

    @staticmethod
    def build_search_url(criteria: Optional[JobSearchCriteria]) -> str:
        params: Dict[str, str] = {}
        if criteria:
            keywords = criteria.primary_query_string()
            if keywords:
                params["keywords"] = keywords
            if criteria.location:
                params["location"] = criteria.location
            if criteria.work_mode:
                wt_map = {"onsite": "1", "remote": "2", "hybrid": "3"}
                wt = wt_map.get(criteria.work_mode.strip().lower())
                if wt:
                    params["f_WT"] = wt
        if not params:
            return "https://www.linkedin.com/jobs/search/"
        return f"https://www.linkedin.com/jobs/search/?{urlencode(params)}"

    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        return SourceStatusInfo(
            source_name=self.name,
            display_name=self.display_name,
            status="search_link_only",
            permitted_api_available=False,
            requires_credentials=True,
            jobs_retrieved=0,
            message=(
                "LinkedIn does not offer a public job-search API (Talent Solutions requires "
                "approved partner access), and unauthorized scraping is disabled. Open the "
                "generated search link directly in your browser."
            ),
            search_url=self.build_search_url(criteria),
        )

    def search(
        self,
        criteria: JobSearchCriteria,
    ) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        return [], self.describe_status(criteria)


class NaukriJobSource(JobSourceAdapter):
    """Search-link adapter for Naukri Jobs (no open public search API; scraping prohibited)."""

    name = "naukri"
    display_name = "Naukri Jobs"
    permitted_api_available = False
    requires_credentials = True

    @staticmethod
    def build_search_url(criteria: Optional[JobSearchCriteria]) -> str:
        if not criteria or not criteria.primary_query_string():
            return "https://www.naukri.com/"
        keywords = criteria.primary_query_string()
        slug = re.sub(r"[^a-z0-9]+", "-", keywords.lower()).strip("-") or "tech"
        path = f"https://www.naukri.com/{slug}-jobs"
        params: Dict[str, str] = {"k": keywords}
        if criteria.location:
            loc_slug = re.sub(r"[^a-z0-9]+", "-", criteria.location.lower()).strip("-")
            if loc_slug:
                path = f"{path}-in-{loc_slug}"
            params["l"] = criteria.location
        if criteria.work_mode and criteria.work_mode.strip().lower() == "remote":
            params["wfhType"] = "2"
        return f"{path}?{urlencode(params, quote_via=quote_plus)}"

    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        return SourceStatusInfo(
            source_name=self.name,
            display_name=self.display_name,
            status="search_link_only",
            permitted_api_available=False,
            requires_credentials=True,
            jobs_retrieved=0,
            message=(
                "Naukri does not provide a public job-search API (enterprise/ATS partner access "
                "only), and unauthorized scraping is disabled. Open the generated search link "
                "directly in your browser."
            ),
            search_url=self.build_search_url(criteria),
        )

    def search(
        self,
        criteria: JobSearchCriteria,
    ) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        return [], self.describe_status(criteria)


class UnstopJobSource(JobSourceAdapter):
    """Link-only adapter for Unstop (no public job-search API; nothing is scraped)."""

    name = "unstop"
    display_name = "Unstop"
    permitted_api_available = False
    requires_credentials = True

    @staticmethod
    def build_search_url(criteria: Optional[JobSearchCriteria]) -> str:
        level = (criteria.experience_level or "").lower() if criteria else ""
        if level in {"intern", "internship"}:
            return "https://unstop.com/internships"
        return "https://unstop.com/jobs"

    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        return SourceStatusInfo(
            source_name=self.name,
            display_name=self.display_name,
            status="search_link_only",
            permitted_api_available=False,
            requires_credentials=True,
            jobs_retrieved=0,
            message=(
                "Unstop has no public job-search API, so its listings can't be searched "
                "automatically. Open the link and search there."
            ),
            search_url=self.build_search_url(criteria),
        )

    def search(
        self,
        criteria: JobSearchCriteria,
    ) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        return [], self.describe_status(criteria)


def _status(source: "JobSourceAdapter", status: str, message: str, jobs: int = 0) -> SourceStatusInfo:
    return SourceStatusInfo(
        source_name=source.name,
        display_name=source.display_name,
        status=status,
        permitted_api_available=True,
        requires_credentials=source.requires_credentials,
        jobs_retrieved=jobs,
        message=message,
    )


_SALARY_PERIOD_TO_YEAR = {"YEAR": 1, "MONTH": 12, "WEEK": 52}


class _LiveKeyMixin:
    """api_key comes from the constructor, or else from .env at the time of use."""

    _explicit_key: Optional[str] = None
    _env_name: str = ""

    @property
    def api_key(self) -> str:
        if self._explicit_key is not None:
            return self._explicit_key.strip()
        return env_value(self._env_name)


# Aggregators: a link to them opens their page, not the employer's application.
_AGGREGATOR_PUBLISHERS = ("jooble", "talent.com", "jobrapido", "adzuna", "jora", "careerjet", "whatjobs")


def _best_apply_link(item: Dict[str, Any]) -> Tuple[str, str]:
    """(apply link, publisher) for a JSearch listing.

    Order: the employer's own page (is_direct), then LinkedIn, then any other
    job board, and aggregators only when nothing else is offered.
    """
    options = [
        o for o in (item.get("apply_options") or [])
        if isinstance(o, dict) and (o.get("apply_link") or "").strip()
    ]

    def rank(option: Dict[str, Any]) -> int:
        publisher = (option.get("publisher") or "").lower()
        if option.get("is_direct"):
            return 0
        if "linkedin" in publisher:
            return 1
        if any(name in publisher for name in _AGGREGATOR_PUBLISHERS):
            return 3
        return 2

    if options:
        best = min(options, key=rank)
        return best["apply_link"].strip(), (best.get("publisher") or "").strip()
    link = (item.get("job_apply_link") or item.get("job_google_link") or "").strip()
    return link, (item.get("job_publisher") or "").strip()


def _jsearch_pages() -> int:
    """JSEARCH_PAGES: pages of 10 jobs per JSearch search (default 2, at most 5)."""
    try:
        return max(1, min(5, int(env_value("JSEARCH_PAGES") or 2)))
    except ValueError:
        return 2


class JSearchJobSource(_LiveKeyMixin, JobSourceAdapter):
    """JSearch (OpenWeb Ninja, via RapidAPI): Google for Jobs listings.

    Returns postings from LinkedIn, Naukri, Indeed, Glassdoor and company
    career sites, each with its own apply link. Needs JSEARCH_API_KEY.
    """

    name = "jsearch"
    _env_name = "JSEARCH_API_KEY"
    display_name = "JSearch (LinkedIn, Naukri, Indeed...)"
    permitted_api_available = True
    requires_credentials = True

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        host: Optional[str] = None,
        country: Optional[str] = None,
        timeout: float = 15.0,
        session: Optional[requests.Session] = None,
    ) -> None:
        self._explicit_key = api_key
        self.host = (host or os.getenv("JSEARCH_HOST", "") or "jsearch.p.rapidapi.com").strip()
        self.country = (country or os.getenv("JOB_COUNTRY", "") or "in").strip().lower()
        self.timeout = timeout
        self._session = session

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        if not self.is_configured():
            return _status(self, "unconfigured", "JSEARCH_API_KEY is not set in backend/.env.")
        return _status(self, "ok", f"JSearch configured for country='{self.country}'.")

    def search(self, criteria: JobSearchCriteria) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        if not self.is_configured():
            return [], self.describe_status(criteria)
        query = criteria.primary_query_string() or "software developer"
        if criteria.location:
            query = f"{query} in {criteria.location}"
        params: Dict[str, Any] = {
            "query": query,
            "page": 1,
            # Each page (10 jobs) costs one request of the monthly quota.
            "num_pages": _jsearch_pages(),
            "country": self.country,
            "date_posted": "month",
        }
        if (criteria.work_mode or "").lower() == "remote":
            params["work_from_home"] = "true"
        if criteria.wants_internships():
            params["employment_types"] = "INTERN"
        elif criteria.job_type == "job":
            params["employment_types"] = "FULLTIME,PARTTIME,CONTRACTOR"
        if self.api_key.startswith("ak_"):
            # OpenWeb Ninja issues JSearch keys directly (ak_...); RapidAPI keys go to RapidAPI.
            url = "https://api.openwebninja.com/jsearch/search"
            headers = {"x-api-key": self.api_key}
        else:
            url = f"https://{self.host}/search"
            headers = {"x-rapidapi-key": self.api_key, "x-rapidapi-host": self.host}
        requester = self._session if self._session is not None else requests
        try:
            resp = requester.get(url, params=params, headers=headers, timeout=self.timeout)
            if resp.status_code in (401, 403):
                return [], _status(self, "unavailable", "JSearch rejected the API key (check JSEARCH_API_KEY and your JSearch subscription).")
            if resp.status_code == 429:
                return [], _status(self, "unavailable", "JSearch monthly request limit reached.")
            if resp.status_code >= 400:
                return [], _status(self, "unavailable", f"JSearch returned HTTP {resp.status_code}.")
            data = resp.json().get("data")
        except (requests.RequestException, ValueError) as exc:
            logger.warning("JSearch request failed: %s", type(exc).__name__)
            return [], _status(self, "unavailable", f"JSearch unavailable ({type(exc).__name__}).")
        raw_jobs = data.get("jobs") if isinstance(data, dict) else data
        retrieved_at = _now_utc_iso()
        listings: List[NormalizedJobListing] = []
        for item in raw_jobs or []:
            if not isinstance(item, dict):
                continue
            title = (item.get("job_title") or "").strip()
            link, publisher = _best_apply_link(item)
            if not title or not link:
                continue
            desc = (item.get("job_description") or "").strip()
            highlights = item.get("job_highlights") or {}
            quals = highlights.get("Qualifications") if isinstance(highlights, dict) else None
            if isinstance(quals, list) and quals:
                desc = "Qualifications:\n" + "\n".join(str(q) for q in quals[:15]) + "\n\n" + desc
            desc = desc[:4000]
            location = item.get("job_location") or ", ".join(
                part for part in (item.get("job_city"), item.get("job_state"), item.get("job_country")) if part
            )
            if item.get("job_country") == "IN" and "india" not in (location or "").lower():
                location = f"{location}, India" if location else "India"
            factor = _SALARY_PERIOD_TO_YEAR.get(str(item.get("job_salary_period") or "").upper())
            low = _as_amount(item.get("job_min_salary"))
            high = _as_amount(item.get("job_max_salary"))
            listings.append(
                NormalizedJobListing(
                    title=title[:255],
                    company=(item.get("employer_name") or "").strip() or None,
                    location=location or None,
                    work_mode="remote" if item.get("job_is_remote") else None,
                    experience_requirements=extract_experience_hint(desc),
                    required_skills=extract_known_skills_from_text(f"{title}\n{desc}"),
                    description=desc or title,
                    source_name=f"{self.name}:{publisher}" if publisher else self.name,
                    source_url=link,
                    posted_date=(item.get("job_posted_at_datetime_utc") or "").strip() or None,
                    retrieved_at=retrieved_at,
                    salary_min=low * factor if low and factor else None,
                    salary_max=high * factor if high and factor else None,
                    salary_currency=(item.get("job_salary_currency") or ("INR" if item.get("job_country") == "IN" else None)),
                    # JSearch states the type; otherwise the title decides.
                    employment_type=(
                        "internship"
                        if "INTERN" in str(item.get("job_employment_types") or item.get("job_employment_type") or "").upper()
                        else None
                    ),
                )
            )
        return listings, _status(self, "ok", f"Retrieved {len(listings)} listing(s) from JSearch.", len(listings))


_NUMBER = re.compile(r"(\d+(?:[.,]\d+)*)\s*([kKlL]|lakh|lpa)?")


def _parse_jooble_salary(text: str) -> Tuple[Optional[int], Optional[int]]:
    """Best-effort yearly range from Jooble's free-text salary ("₹25k - ₹40k per month")."""
    if not text:
        return None, None
    low_text = text.lower()
    values = []
    found = _NUMBER.findall(text)
    # In "3 - 6 LPA" the unit after the last number applies to the whole range.
    last_unit = next((u for _, u in reversed(found) if u), "")
    for number, unit in found:
        try:
            value = float(number.replace(",", ""))
        except ValueError:
            continue
        unit = (unit or last_unit).lower()
        if unit == "k":
            value *= 1_000
        elif unit in {"l", "lakh", "lpa"}:
            value *= 100_000
        values.append(value)
    if not values:
        return None, None
    if "month" in low_text:
        values = [v * 12 for v in values]
    elif "hour" in low_text or "week" in low_text or "day" in low_text:
        return None, None
    values = [int(v) for v in values if v >= 1000]
    if not values:
        return None, None
    return min(values), max(values)


class JoobleJobSource(_LiveKeyMixin, JobSourceAdapter):
    """Jooble REST API: a job aggregator with many Indian listings. Needs JOOBLE_API_KEY."""

    name = "jooble"
    _env_name = "JOOBLE_API_KEY"
    display_name = "Jooble"
    permitted_api_available = True
    requires_credentials = True

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        timeout: float = _DEFAULT_TIMEOUT,
        session: Optional[requests.Session] = None,
    ) -> None:
        self._explicit_key = api_key
        self.timeout = timeout
        self._session = session

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        if not self.is_configured():
            return _status(self, "unconfigured", "JOOBLE_API_KEY is not set in backend/.env.")
        return _status(self, "ok", "Jooble configured.")

    def search(self, criteria: JobSearchCriteria) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        if not self.is_configured():
            return [], self.describe_status(criteria)
        body: Dict[str, Any] = {
            "keywords": criteria.primary_query_string() or "software developer",
            "location": criteria.location or "India",
            "page": 1,
            "ResultOnPage": min(max(criteria.limit, 10), 30),
        }
        if criteria.min_salary:
            body["salary"] = int(criteria.min_salary)
        requester = self._session if self._session is not None else requests
        try:
            resp = requester.post(f"https://jooble.org/api/{self.api_key}", json=body, timeout=self.timeout)
            if resp.status_code == 403:
                if "json" not in resp.headers.get("content-type", ""):
                    # A web page, not an API answer: Jooble's firewall blocks this server.
                    logger.warning("Jooble blocked requests from this server (HTTP 403 page).")
                    return [], _status(self, "unavailable", "Jooble is blocking requests from this server's network.")
                return [], _status(self, "unavailable", "Jooble rejected the API key (check JOOBLE_API_KEY).")
            if resp.status_code == 429:
                return [], _status(self, "unavailable", "Jooble daily request limit reached.")
            if resp.status_code >= 400:
                return [], _status(self, "unavailable", f"Jooble returned HTTP {resp.status_code}.")
            raw_jobs = resp.json().get("jobs") or []
            if not raw_jobs and body["location"].lower() != "india":
                # Jooble often has nothing filed under a city name; widen to the country.
                body["location"] = "India"
                resp = requester.post(f"https://jooble.org/api/{self.api_key}", json=body, timeout=self.timeout)
                if resp.status_code < 400:
                    raw_jobs = resp.json().get("jobs") or []
        except (requests.RequestException, ValueError) as exc:
            logger.warning("Jooble request failed: %s", type(exc).__name__)
            return [], _status(self, "unavailable", f"Jooble unavailable ({type(exc).__name__}).")
        retrieved_at = _now_utc_iso()
        listings: List[NormalizedJobListing] = []
        for item in raw_jobs:
            if not isinstance(item, dict):
                continue
            title = html_to_text(item.get("title") or "", max_chars=255)
            link = (item.get("link") or "").strip()
            if not title or not link:
                continue
            desc = html_to_text(item.get("snippet") or "")
            low, high = _parse_jooble_salary(item.get("salary") or "")
            listings.append(
                NormalizedJobListing(
                    title=title,
                    company=(item.get("company") or "").strip() or None,
                    location=(item.get("location") or "").strip() or None,
                    work_mode="remote" if "remote" in f"{title} {item.get('location') or ''}".lower() else None,
                    experience_requirements=extract_experience_hint(desc),
                    required_skills=extract_known_skills_from_text(f"{title}\n{desc}"),
                    description=desc or title,
                    source_name=self.name,
                    source_url=link,
                    posted_date=(item.get("updated") or "").strip() or None,
                    retrieved_at=retrieved_at,
                    salary_min=low,
                    salary_max=high,
                    salary_currency="INR" if low and "₹" in (item.get("salary") or "") else None,
                )
            )
        return listings, _status(self, "ok", f"Retrieved {len(listings)} listing(s) from Jooble.", len(listings))


_ROLE_SUFFIXES = {"executive", "specialist", "associate", "agent", "officer", "representative", "staff"}


def _title_variants(role: str) -> List[str]:
    """Title phrases to match: Jobspipe matches each as a substring of the job title.

    "customer support executive" also matches "customer support" and
    "support executive", so near-identical titles are not missed.
    """
    role = " ".join(role.split())
    words = role.split()
    variants = [role]
    if len(words) >= 3:
        variants += [" ".join(words[:2]), " ".join(words[-2:])]
    elif len(words) == 2 and words[-1].lower() in _ROLE_SUFFIXES:
        variants.append(words[0])
    seen, out = set(), []
    for v in variants:
        if v.lower() not in seen and len(v) >= 3:
            seen.add(v.lower())
            out.append(v)
    return out


class JobspipeJobSource(_LiveKeyMixin, JobSourceAdapter):
    """Jobspipe: live postings from LinkedIn, Indeed and company career sites.

    Needs JOBSPIPE_API_KEY (jp_live_...). One credit per job returned; the
    free tier is 1,000 credits once, so JOBSPIPE_PAGE_SIZE (default 20, free
    tier max 25) sets how many jobs one title search may cost.
    """

    name = "jobspipe"
    _env_name = "JOBSPIPE_API_KEY"
    display_name = "Jobspipe (LinkedIn, Indeed)"
    permitted_api_available = True
    requires_credentials = True
    _URL = "https://api.jobspipe.dev/v1/jobs/search"

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        country: Optional[str] = None,
        page_size: Optional[int] = None,
        timeout: float = 15.0,
        session: Optional[requests.Session] = None,
    ) -> None:
        self._explicit_key = api_key
        self.country = (country or os.getenv("JOB_COUNTRY", "") or "in").strip().upper()
        self._page_size = page_size
        self.timeout = timeout
        self._session = session

    @property
    def page_size(self) -> int:
        if self._page_size is not None:
            return self._page_size
        try:
            return max(1, min(100, int(env_value("JOBSPIPE_PAGE_SIZE") or 20)))
        except ValueError:
            return 20

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        if not self.is_configured():
            return _status(self, "unconfigured", "JOBSPIPE_API_KEY is not set in backend/.env.")
        return _status(self, "ok", "Jobspipe configured.")

    def _post(self, body: Dict[str, Any]) -> Tuple[Optional[List[Dict[str, Any]]], Optional[SourceStatusInfo]]:
        requester = self._session if self._session is not None else requests
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            resp = requester.post(self._URL, json=body, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            logger.warning("Jobspipe request failed: %s", type(exc).__name__)
            return None, _status(self, "unavailable", f"Jobspipe unavailable ({type(exc).__name__}).")
        if resp.status_code == 401:
            return None, _status(self, "unavailable", "Jobspipe rejected the API key (check JOBSPIPE_API_KEY).")
        if resp.status_code == 402:
            return None, _status(self, "unavailable", "Jobspipe credits are used up.")
        if resp.status_code == 429:
            return None, _status(self, "unavailable", "Jobspipe rate limit reached; try again shortly.")
        if resp.status_code >= 400:
            return None, _status(self, "unavailable", f"Jobspipe returned HTTP {resp.status_code}.")
        try:
            data = resp.json().get("data") or []
        except (ValueError, AttributeError):
            return None, _status(self, "unavailable", "Jobspipe sent an unreadable reply.")
        return [d for d in data if isinstance(d, dict)], None

    def search(self, criteria: JobSearchCriteria) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        if not self.is_configured():
            return [], self.describe_status(criteria)
        role = criteria.primary_query_string() or "software developer"
        body: Dict[str, Any] = {
            "job_title_or": _title_variants(role),
            "job_country_code_or": [self.country],
            "posted_at_max_age_days": 30,
            "limit": self.page_size,
        }
        if criteria.job_type == "job":
            body["job_title_not"] = ["intern", "internship", "apprentice"]
        if (criteria.work_mode or "").lower() == "remote":
            body["remote"] = True
        place = (criteria.location or "").strip()
        if place and place.lower() not in {"india", "anywhere", "anywhere in india", "remote"}:
            body["job_location_or"] = [place.split(",")[0].strip()]
        raw, failed = self._post(body)
        if failed:
            return [], failed
        if not raw and "job_location_or" in body:
            # Nothing filed under that city: widen to the whole country (empty replies are free).
            body = {k: v for k, v in body.items() if k != "job_location_or"}
            raw, failed = self._post(body)
            if failed:
                return [], failed
        retrieved_at = _now_utc_iso()
        listings: List[NormalizedJobListing] = []
        for item in raw or []:
            title = (item.get("job_title") or "").strip()
            # The employer's own apply page when the board gives one, else the posting.
            link = (item.get("final_url") or item.get("url") or item.get("source_url") or "").strip()
            if not title or not link:
                continue
            desc = (item.get("description") or "").strip()[:4000]
            low = _as_amount(item.get("min_annual_salary"))
            high = _as_amount(item.get("max_annual_salary"))
            provider = ""
            sources = item.get("sources")
            if isinstance(sources, list) and sources and isinstance(sources[0], dict):
                provider = str(sources[0].get("provider") or "").strip()
            listings.append(
                NormalizedJobListing(
                    title=title[:255],
                    company=(item.get("company") or "").strip() or None,
                    location=(item.get("location") or "").strip() or None,
                    work_mode="remote" if item.get("remote") else (item.get("work_arrangement") or None),
                    experience_requirements=extract_experience_hint(desc),
                    required_skills=extract_known_skills_from_text(f"{title}\n{desc}"),
                    description=desc or title,
                    source_name=f"{self.name}:{provider}" if provider else self.name,
                    source_url=link,
                    posted_date=(item.get("date_posted") or "").strip() or None,
                    retrieved_at=retrieved_at,
                    salary_min=low,
                    salary_max=high,
                    salary_currency=(item.get("salary_currency") or None) if (low or high) else None,
                )
            )
        return listings, _status(self, "ok", f"Retrieved {len(listings)} listing(s) from Jobspipe.", len(listings))


_CAREERJET_PERIOD_TO_YEAR = {"Y": 1, "M": 12, "W": 52, "D": 260, "H": 2080}


def _careerjet_date(value: str) -> Optional[str]:
    """Careerjet dates ("Wed, 15 Nov 2025 19:13:43 GMT") as ISO 8601."""
    from email.utils import parsedate_to_datetime

    try:
        return parsedate_to_datetime(value).isoformat() if value else None
    except (TypeError, ValueError, IndexError):
        return None


class CareerjetJobSource(_LiveKeyMixin, JobSourceAdapter):
    """Careerjet partner API (v4): a large job search engine with Indian listings.

    Needs CAREERJET_API_KEY, and the server's public IP address must be
    declared in the Careerjet publisher account (calls from other addresses
    are refused). Each call must say who the search is for: the person's IP
    address and browser, which the request middleware provides.
    """

    name = "careerjet"
    _env_name = "CAREERJET_API_KEY"
    display_name = "Careerjet"
    permitted_api_available = True
    requires_credentials = True
    _URL = "https://search.api.careerjet.net/v4/query"

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        locale: Optional[str] = None,
        timeout: float = _DEFAULT_TIMEOUT,
        session: Optional[requests.Session] = None,
    ) -> None:
        self._explicit_key = api_key
        self._locale = locale
        self.timeout = timeout
        self._session = session

    @property
    def locale(self) -> str:
        return (self._locale or env_value("CAREERJET_LOCALE") or "en_IN").strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def describe_status(self, criteria: Optional[JobSearchCriteria] = None) -> SourceStatusInfo:
        if not self.is_configured():
            return _status(self, "unconfigured", "CAREERJET_API_KEY is not set in backend/.env.")
        return _status(self, "ok", "Careerjet configured.")

    def search(self, criteria: JobSearchCriteria) -> Tuple[List[NormalizedJobListing], SourceStatusInfo]:
        if not self.is_configured():
            return [], self.describe_status(criteria)
        params: Dict[str, Any] = {
            "locale_code": self.locale,
            "keywords": criteria.primary_query_string() or "software developer",
            "page_size": min(max(criteria.limit, 10), 50),
            "fragment_size": 600,
            "user_ip": criteria.client_ip or "127.0.0.1",
            "user_agent": criteria.client_agent or "Mozilla/5.0 (Veyro AI)",
        }
        place = (criteria.location or "").strip()
        if place and place.lower() not in {"india", "anywhere", "anywhere in india", "remote"}:
            params["location"] = place
        if criteria.wants_internships():
            params["contract_type"] = "i"
        requester = self._session if self._session is not None else requests
        try:
            resp = requester.get(self._URL, params=params, auth=(self.api_key, ""), timeout=self.timeout)
            if resp.status_code == 403:
                detail = ""
                try:
                    detail = str(resp.json().get("error") or "")
                except ValueError:
                    pass
                if "ip" in detail.lower():
                    return [], _status(
                        self, "unavailable",
                        f"Careerjet refused this server's address ({detail.split('IP')[-1].strip()}). "
                        "Add it under API settings in your Careerjet publisher account.",
                    )
                return [], _status(self, "unavailable", "Careerjet rejected the API key (check CAREERJET_API_KEY).")
            if resp.status_code == 400:
                return [], _status(self, "unavailable", f"Careerjet refused the search (locale {self.locale}).")
            if resp.status_code >= 400:
                return [], _status(self, "unavailable", f"Careerjet returned HTTP {resp.status_code}.")
            data = resp.json()
        except (requests.RequestException, ValueError) as exc:
            logger.warning("Careerjet request failed: %s", type(exc).__name__)
            return [], _status(self, "unavailable", f"Careerjet unavailable ({type(exc).__name__}).")
        raw_jobs = data.get("jobs") if isinstance(data, dict) and data.get("type") == "JOBS" else []
        retrieved_at = _now_utc_iso()
        listings: List[NormalizedJobListing] = []
        for item in raw_jobs or []:
            if not isinstance(item, dict):
                continue
            title = html_to_text(item.get("title") or "", max_chars=255)
            link = (item.get("url") or "").strip()  # Careerjet's tracking link: kept as is
            if not title or not link:
                continue
            desc = html_to_text(item.get("description") or "")
            factor = _CAREERJET_PERIOD_TO_YEAR.get(str(item.get("salary_type") or "").upper())
            low = _as_amount(item.get("salary_min"))
            high = _as_amount(item.get("salary_max"))
            listings.append(
                NormalizedJobListing(
                    title=title,
                    company=(item.get("company") or "").strip() or None,
                    location=(item.get("locations") or "").strip() or None,
                    work_mode="remote" if "remote" in f"{title} {item.get('locations') or ''}".lower() else None,
                    experience_requirements=extract_experience_hint(desc),
                    required_skills=extract_known_skills_from_text(f"{title}\n{desc}"),
                    description=desc or title,
                    source_name=self.name,
                    source_url=link,
                    posted_date=_careerjet_date(item.get("date") or ""),
                    retrieved_at=retrieved_at,
                    salary_min=low * factor if low and factor else None,
                    salary_max=high * factor if high and factor else None,
                    salary_currency=(item.get("salary_currency_code") or None) if (low or high) else None,
                )
            )
        return listings, _status(self, "ok", f"Retrieved {len(listings)} listing(s) from Careerjet.", len(listings))


def default_job_sources() -> List[JobSourceAdapter]:
    """Job feeds that return real listings. LinkedIn/Naukri postings come via JSearch."""
    # Arbeitnow (mostly German listings) is left out: for an India job search it
    # mostly added noise. ArbeitnowJobSource still works if passed in explicitly.
    return [
        JSearchJobSource(),
        JobspipeJobSource(),
        CareerjetJobSource(),
        JoobleJobSource(),
        AdzunaJobSource(),
        RemotiveJobSource(),
    ]
