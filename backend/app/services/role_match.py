"""Does a job belong to the kind of work the person searched for?

Works for any occupation (hotel, shipping, nursing, software...) by comparing
words, not by a fixed list of fields. Job feeds pad thin results with loosely
related listings, so every listing is checked before it is shown:

    TITLE        the job title names the work that was searched for
    SIMILAR      a job in the same line of work (a "Backend Engineer" whose
                 description asks for Python, when Python was searched)
    DESCRIPTION  only the description mentions it (may be a coincidence:
                 "shipping new features" is not a shipping job)
    NONE         no mention at all
"""

from __future__ import annotations

import re
from typing import List, Sequence, Set

from app.services.core_skills import canonical, domain_of_title, is_core_skill

NONE, DESCRIPTION, SIMILAR, TITLE = 0, 1, 2, 3

_TECH = {"software", "data"}

# Words that say nothing about the kind of work.
_FILLER = {
    "a", "an", "the", "and", "or", "of", "in", "for", "to", "with", "at", "on", "any", "all",
    "job", "jobs", "work", "role", "roles", "vacancy", "vacancies", "opening", "openings",
    "career", "careers", "position", "fresher", "freshers", "intern", "interns", "internship",
    "internships", "trainee", "senior", "junior", "entry", "level", "part", "full", "time",
    "remote", "home", "india", "related", "field", "industry", "sector",
}
# Words shared by many kinds of work: ignored when the title has a clearer word.
_GENERIC = {
    "manager", "management", "executive", "officer", "specialist", "associate", "staff",
    "assistant", "engineer", "engineering", "developer", "development", "supervisor",
    "coordinator", "representative", "agent", "operator", "worker", "helper", "boy", "girl",
    "person", "professional", "expert", "lead", "head", "process", "operations", "services",
    "service",
}
# Phrases that are one idea, however they are spelled.
_PHRASES = (
    (re.compile(r"\bfull[\s-]?stack\b"), "fullstack"),
    (re.compile(r"\bfront[\s-]?end\b"), "frontend"),
    (re.compile(r"\bback[\s-]?end\b"), "backend"),
    (re.compile(r"\bdata[\s-]entry\b"), "dataentry"),
    (re.compile(r"\bhotels?\b|\bhospitality\b|\bhotelier\b"), "hotel"),
    (re.compile(r"\bnode\.?\s?js\b"), "nodejs"),
    (re.compile(r"\breact\.?\s?js\b"), "react"),
)
_WORD = re.compile(r"[a-z0-9][a-z0-9+#]*")
_SUFFIXES = (
    "ments", "ment", "ings", "ing", "icians", "ician", "ical", "ians", "ian", "ants", "ant",
    "ers", "er", "ors", "or", "ies", "es", "s", "e", "y",
)


def _words(text: str) -> List[str]:
    low = (text or "").lower()
    for pattern, replacement in _PHRASES:
        low = pattern.sub(replacement, low)
    return _WORD.findall(low)


def _stem(word: str) -> str:
    """A rough root, so shipping/shipment/shipper and nurse/nursing compare equal."""
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)]
            break
    if len(word) >= 5 and word[-1] == word[-2]:
        word = word[:-1]  # shipp(ing) -> ship
    return word


def _stems(text: str) -> Set[str]:
    return {_stem(w) for w in _words(text)}


def _key_words(role: str) -> List[str]:
    """The words of a searched title that say what the work is."""
    words = [w for w in _words(role) if w not in _FILLER]
    return [w for w in words if w not in _GENERIC] or words


def searchable_roles(roles: Sequence[str]) -> List[str]:
    """The searched titles that name a kind of work ("any job" does not)."""
    return [r.strip() for r in roles if r and _key_words(r)]


def role_relevance(roles: Sequence[str], title: str, description: str = "") -> int:
    """How clearly a job matches any of the searched titles: TITLE, SIMILAR, DESCRIPTION or NONE."""
    title_stems = _stems(title)
    all_stems = title_stems | _stems(description)
    best = NONE
    for role in roles:
        keys = _key_words(role)
        if not keys:
            continue
        wanted = {_stem(w) for w in keys}
        if wanted <= title_stems:
            if domain_of_title(title) in _TECH and domain_of_title(role) not in _TECH:
                # "Software Engineer - Shipping" is a software job, not a shipping one.
                best = max(best, DESCRIPTION)
                continue
            return TITLE
        # "Software engineer" jobs are often titled "SDE" or "Backend Developer".
        if set(keys) == {"software"} and domain_of_title(title) == "software":
            best = max(best, SIMILAR)
        elif wanted <= all_stems:
            # A named technology in the description (Python, React) is solid evidence.
            named_skill = all(is_core_skill(canonical(w)) for w in keys)
            best = max(best, SIMILAR if named_skill else DESCRIPTION)
    return best
