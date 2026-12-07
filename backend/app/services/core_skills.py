"""Core-skill extraction and domain checks for job recommendations.

Job sites attach loose tags to listings ("healthcare", "admin", "documentation").
Only real, checkable technical skills count as *core* skills, and a job is
recommended only when it is in the candidate's field and the candidate is
missing at most one of its core skills.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Set

from app.services.job_sources import KNOWN_SKILLS

# Most core skills shown or checked per job.
MAX_CORE_SKILLS = 6
# A job is still recommended when this many of its core skills are missing.
MAX_MISSING_CORE = 1

# Alternative spellings mapped to one canonical lowercase name.
_ALIASES: Dict[str, str] = {
    "js": "javascript",
    "ts": "typescript",
    "nodejs": "node.js",
    "node": "node.js",
    "node js": "node.js",
    "reactjs": "react",
    "react.js": "react",
    "react js": "react",
    "nextjs": "next.js",
    "next": "next.js",
    "vuejs": "vue",
    "vue.js": "vue",
    "postgres": "postgresql",
    "k8s": "kubernetes",
    "ml": "machine learning",
    "golang": "go",
    "github": "git",
    "gitlab": "git",
    "amazon web services": "aws",
    "google cloud": "gcp",
    "google cloud platform": "gcp",
    "sklearn": "scikit-learn",
    "scikit learn": "scikit-learn",
    "tailwind": "tailwind css",
    "rest api": "rest",
    "restful": "rest",
    "express": "express.js",
    "html5": "html",
    "css3": "css",
}

# Extra real skills that job tags often use but KNOWN_SKILLS lacks.
_EXTRA_SKILLS = (
    "Spring", "Kotlin", "Swift", "Flutter", "React Native", "Android", "iOS",
    "PHP", "Laravel", "Ruby", "Rails", "Scala", "Power BI", "Tableau",
    "Excel", "Spark", "Hadoop", "Airflow", "Terraform", "Jenkins", "Selenium",
    "Figma", "Solidity", "Unity", "Data Analysis", "Statistics",
)

_VOCAB: Dict[str, str] = {}
for _skill in tuple(KNOWN_SKILLS) + _EXTRA_SKILLS:
    _VOCAB[_skill.lower()] = _skill


def canonical(skill: str) -> str:
    """Lowercase canonical name for a skill, resolving common aliases."""
    low = " ".join((skill or "").lower().split())
    return _ALIASES.get(low, low)


def is_core_skill(skill: str) -> bool:
    """True if the skill is a recognised technical skill, not a loose topic tag."""
    return canonical(skill) in _VOCAB


def display_name(skill: str) -> str:
    return _VOCAB.get(canonical(skill), skill.strip())


def _mentions(skill: str, text: str) -> int:
    names = {canonical(skill)} | {alias for alias, target in _ALIASES.items() if target == canonical(skill)}
    total = 0
    for name in names:
        pattern = r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9+#])"
        total += len(re.findall(pattern, text))
    return total


# Skill names that are also ordinary words ("to go", "the rest", "excel at").
# These count only when the title names them or the description writes them
# the way the skill is written (case-sensitive, or the long form).
_AMBIGUOUS: Dict[str, str] = {
    "go": r"\bGolang\b|(?:^|[\s,(/])Go(?=\s*[,/)]|\s+(?:and|or|developer|engineer)\b)",
    "rest": r"\bREST(?:ful)?\b",
    "rust": r"\bRust\b",
    "spring": r"\bSpring(?:\s+Boot)?\b",
    "swift": r"\bSwift(?:UI)?\b",
    "excel": r"\b(?:MS |Microsoft )?Excel\b(?!\s+(?:at|in)\b)",
    "unity": r"\bUnity(?:3D)?\b",
    "rails": r"\b(?:Ruby on )?Rails\b",
}


def _confirmed(skill: str, title: str, description: str) -> bool:
    """Ambiguous skills must be clearly meant as the skill; others pass."""
    pattern = _AMBIGUOUS.get(canonical(skill))
    if pattern is None:
        return True
    return bool(re.search(pattern, title or "")) or bool(re.search(pattern, description or ""))


def core_skills_for_job(title: str, description: str, skills: Iterable[str]) -> List[str]:
    """Return the job's most important technical skills, most important first.

    A skill ranks higher when it is in the title, then by how often the
    description mentions it. Loose tags that are not real skills are dropped.
    """
    title_low = (title or "").lower()
    desc_low = (description or "").lower()
    seen: Set[str] = set()
    scored = []
    for order, skill in enumerate(skills or []):
        canon = canonical(skill)
        if canon in seen or canon not in _VOCAB or not _confirmed(skill, title, description):
            continue
        seen.add(canon)
        in_title = _mentions(skill, title_low) > 0
        scored.append((not in_title, -_mentions(skill, desc_low), order, display_name(skill)))
    scored.sort()
    return [item[3] for item in scored[:MAX_CORE_SKILLS]]


def candidate_has(skill: str, candidate_canon: Set[str]) -> bool:
    return canonical(skill) in candidate_canon


# ---------------------------------------------------------------- domains ---

# Title keywords for each field. The first matching field wins, so the
# more specific non-tech fields are listed before the general tech words.
_DOMAIN_KEYWORDS = (
    ("hardware", ("mechanical", "electrical", "civil", "hardware", "aircraft", "aerospace", "controls engineer", "dsp", "chemical", "structural", "automotive")),
    ("legal", ("legal", "lawyer", "attorney", "paralegal", "compliance")),
    ("management", ("head of", "chief", "product owner", "product manager", "project manag", "supervisor", "director", "real estate", "construction", "warehouse", "operations manager")),
    ("healthcare", ("nurse", "doctor", "physician", "therap", "clinical", "medical", "pharmac", "dental", "caregiver", "psychiatr")),
    ("sales", ("sales", "account executive", "business development", "bdr", "sdr")),
    ("marketing", ("marketing", "seo", "social media", "growth", "brand")),
    ("support", ("customer support", "customer success", "customer service", "support specialist", "help desk", "call center")),
    ("admin", ("assistant", "office", "receptionist", "administrative", "secretary", "virtual assistant", "data entry", "clerk")),
    ("finance", ("accountant", "accounting", "finance", "bookkeep", "auditor", "tax", "payroll")),
    ("hr", ("recruit", "talent", "human resources", " hr ", "people partner")),
    ("content", ("writer", "editor", "copywrit", "content", "journalist", "translator")),
    ("design", ("designer", "ui/ux", "ux", "graphic", "illustrat")),
    ("data", ("data scien", "data analy", "data engineer", "machine learning", "ml engineer", "ai engineer", "analytics", "nlp", "deep learning")),
    ("software", ("developer", "engineer", "programmer", "full stack", "full-stack", "fullstack", "backend", "back-end", "frontend", "front-end", "sde", "devops", "software", "web", "mobile", "android", "ios", "qa", "tester", "sre", "cloud", "python", "java", "react")),
)

# Fields close enough that a candidate in one can apply to the other.
_COMPATIBLE = {
    "software": {"software", "data"},
    "data": {"data", "software"},
}

_SOFTWARE_SKILLS = {
    "python", "java", "javascript", "typescript", "c++", "c#", "go", "rust", "react",
    "node.js", "django", "flask", "fastapi", "next.js", "angular", "vue", "html", "css",
    "sql", "docker", "kubernetes", "aws", "git", "rest", "graphql", "kotlin", "swift",
    "flutter", "php", "spring",
}
_DATA_SKILLS = {
    "machine learning", "deep learning", "nlp", "pytorch", "tensorflow", "scikit-learn",
    "pandas", "numpy", "rag", "langchain", "llm", "power bi", "tableau", "spark",
    "statistics", "data analysis",
}


def domain_of_title(title: str) -> Optional[str]:
    """Classify a job title or target role into a field, or None if unclear."""
    padded = f" {(title or '').lower()} "
    for domain, keywords in _DOMAIN_KEYWORDS:
        # Keywords must start a word, so "ux" does not match "linux".
        if any(re.search(r"(?<![a-z])" + re.escape(k.strip()), padded) for k in keywords):
            return domain
    return None


def candidate_domain(preferred_role: Optional[str], candidate_skills: Iterable[str]) -> Optional[str]:
    """The candidate's field: from the target role if given, else from resume skills."""
    if preferred_role and preferred_role.strip():
        from_role = domain_of_title(preferred_role)
        if from_role:
            return from_role
    canon = {canonical(s) for s in candidate_skills or []}
    data_hits = len(canon & _DATA_SKILLS)
    software_hits = len(canon & _SOFTWARE_SKILLS)
    if data_hits == 0 and software_hits == 0:
        return None
    return "data" if data_hits > software_hits else "software"


def domains_compatible(candidate: Optional[str], job: Optional[str]) -> bool:
    """True unless both fields are known and do not fit each other."""
    if candidate is None or job is None:
        return True
    return job in _COMPATIBLE.get(candidate, {candidate})
