"""Section-aware document chunking utilities for VEYRO AI RAG."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
import re
from typing import List, Optional, Sequence, Tuple

# all-MiniLM-L6-v2 reads only the first 256 tokens of a chunk. 600 characters
# stays under that even for dense skill lists.
DEFAULT_CHUNK_SIZE = 600
DEFAULT_CHUNK_OVERLAP = 150

_KNOWN_RESUME_HEADERS = {
    "summary",
    "professional summary",
    "objective",
    "skills",
    "technical skills",
    "core competencies",
    "personal skills",
    "experience",
    "work experience",
    "professional experience",
    "projects",
    "education",
    "certifications",
    "publications",
    "publication",
    "languages",
    "awards",
    "achievements",
    "interests",
    "responsibilities",
    "requirements",
    "qualifications",
}


# Words that mark an all-caps line as a section heading.
_HEADING_WORDS = {
    "summary", "objective", "profile", "about", "skills", "competencies", "experience",
    "employment", "history", "work", "projects", "project", "education", "academic",
    "academics", "certifications", "certificates", "courses", "coursework", "training",
    "publications", "languages", "awards", "honors", "achievements", "accomplishments",
    "interests", "hobbies", "activities", "volunteering", "volunteer", "leadership",
    "internships", "internship", "responsibilities", "requirements", "qualifications",
    "contact", "references", "overview", "benefits", "technologies", "tools", "strengths",
    "declaration", "details",
}


@dataclass(frozen=True)
class TextChunk:
    """A semantically coherent text chunk with source position metadata."""

    text: str
    chunk_index: int
    page_number: Optional[int] = None
    section: Optional[str] = None


def get_chunk_config() -> Tuple[int, int]:
    """Return configured (chunk_size, chunk_overlap) from environment variables."""
    try:
        chunk_size = max(150, int(os.getenv("RAG_CHUNK_SIZE", str(DEFAULT_CHUNK_SIZE))))
    except ValueError:
        chunk_size = DEFAULT_CHUNK_SIZE

    try:
        chunk_overlap = max(0, int(os.getenv("RAG_CHUNK_OVERLAP", str(DEFAULT_CHUNK_OVERLAP))))
    except ValueError:
        chunk_overlap = DEFAULT_CHUNK_OVERLAP

    if chunk_overlap >= chunk_size:
        chunk_overlap = max(0, chunk_size // 4)
    return chunk_size, chunk_overlap


def compute_content_hash(text: str) -> str:
    """Compute a stable SHA-256 hash of normalized source text."""
    normalized = re.sub(r"\s+", " ", (text or "").strip())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _is_section_heading(line: str) -> bool:
    """Detect whether a single line looks like a resume or document section heading."""
    stripped = line.strip()
    if not stripped or len(stripped) > 65:
        return False
    if stripped.startswith("#"):
        return True
    cleaned = stripped.rstrip(":").strip().lower()
    if cleaned in _KNOWN_RESUME_HEADERS:
        return True
    # Short all-caps line that uses a heading word, e.g. "WORK HISTORY" or
    # "ACADEMIC PROJECTS". Requiring a heading word keeps a name ("ARJUN
    # MEHTA") or a skill list ("PYTHON, SQL") from starting a new section.
    letters = [ch for ch in stripped if ch.isalpha()]
    if (
        len(letters) >= 3
        and stripped == stripped.upper()
        and not stripped.endswith(".")
        and len(stripped.split()) <= 6
        and not any(ch in stripped for ch in ",|@/")
        and any(word in _HEADING_WORDS for word in re.findall(r"[a-z]+", cleaned))
    ):
        return True
    return False


def _split_into_sections(text: str) -> List[Tuple[Optional[str], str]]:
    """Split text into (section_name, section_body) blocks without breaking sections."""
    lines = text.splitlines()
    sections: List[Tuple[Optional[str], List[str]]] = []
    current_section: Optional[str] = None
    current_lines: List[str] = []

    for line in lines:
        if _is_section_heading(line):
            if current_lines:
                body = "\n".join(current_lines).strip()
                if body:
                    sections.append((current_section, [body]))
                current_lines = []
            current_section = line.lstrip("#").rstrip(":").strip()
            current_lines.append(line.strip())
        else:
            current_lines.append(line)

    if current_lines:
        body = "\n".join(current_lines).strip()
        if body:
            sections.append((current_section, [body]))

    return [(sec, "\n".join(parts).strip()) for sec, parts in sections if parts]


def _split_large_block(text: str, chunk_size: int, chunk_overlap: int) -> List[str]:
    """Split an oversized block at sentence, line, or word boundaries."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    # Split into sentence/line units first
    raw_units = re.split(r"(?<=[.!?])\s+|\n+", cleaned)
    units = [u.strip() for u in raw_units if u and u.strip()]

    chunks: List[str] = []
    current = ""

    for unit in units:
        if len(unit) > chunk_size:
            if current:
                chunks.append(current)
                current = ""
            # Word-boundary split for unusually long unbroken unit
            words = unit.split()
            word_buf = ""
            for word in words:
                candidate = f"{word_buf} {word}".strip() if word_buf else word
                if len(candidate) <= chunk_size:
                    word_buf = candidate
                else:
                    if word_buf:
                        chunks.append(word_buf)
                    if len(word) > chunk_size:
                        # Hard slice only for single token exceeding chunk_size
                        for start in range(0, len(word), chunk_size):
                            chunks.append(word[start : start + chunk_size])
                        word_buf = ""
                    else:
                        word_buf = word
            if word_buf:
                current = word_buf
            continue

        candidate = f"{current}\n{unit}".strip() if current else unit
        if len(candidate) <= chunk_size:
            current = candidate
        else:
            chunks.append(current)
            if chunk_overlap > 0:
                overlap_tail = current[-chunk_overlap:].lstrip()
                # Advance to a clean word boundary inside overlap_tail
                space_idx = overlap_tail.find(" ")
                if space_idx > 0 and space_idx < len(overlap_tail) - 1:
                    overlap_tail = overlap_tail[space_idx + 1 :]
                merged = f"{overlap_tail}\n{unit}".strip() if overlap_tail else unit
                current = merged if len(merged) <= chunk_size else unit
            else:
                current = unit

    if current:
        chunks.append(current)

    return chunks


def chunk_pages(
    pages: Sequence[Tuple[Optional[int], str]],
    *,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
) -> List[TextChunk]:
    """Chunk a sequence of (page_number, text) pairs while preserving sections and pages."""
    default_size, default_overlap = get_chunk_config()
    eff_size = chunk_size if chunk_size is not None else default_size
    eff_overlap = chunk_overlap if chunk_overlap is not None else default_overlap

    result: List[TextChunk] = []
    next_index = 0

    for page_num, page_text in pages:
        cleaned_page = (page_text or "").strip()
        if not cleaned_page:
            continue

        sections = _split_into_sections(cleaned_page)
        if not sections:
            sections = [(None, cleaned_page)]

        # Merge consecutive tiny sections only if neither exceeds threshold?
        # Better: keep distinct sections intact when substantial, or combine tiny
        # orphan headings with the following content.
        for section_name, section_body in sections:
            piece_texts = _split_large_block(section_body, eff_size, eff_overlap)
            for piece in piece_texts:
                if piece.strip():
                    result.append(
                        TextChunk(
                            text=piece.strip(),
                            chunk_index=next_index,
                            page_number=page_num,
                            section=section_name,
                        )
                    )
                    next_index += 1

    return result


def chunk_document(
    text: str,
    *,
    chunk_size: Optional[int] = None,
    chunk_overlap: Optional[int] = None,
    page_number: Optional[int] = None,
) -> List[TextChunk]:
    """Chunk a single text document into section-aware chunks."""
    if not text or not text.strip():
        return []
    return chunk_pages(
        [(page_number, text)],
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
