"""PDF text extraction utilities for resumes."""

from pathlib import Path
from typing import List, Tuple
import pymupdf


def extract_pages_from_pdf(file_path: str | Path) -> List[Tuple[int, str]]:
    """Extract (1-based page_number, text) pairs for non-empty PDF pages."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF file not found: {path}")

    pages: List[Tuple[int, str]] = []
    with pymupdf.open(path) as doc:
        for index, page in enumerate(doc, start=1):
            # sort=True reads text top-to-bottom, left-to-right, which keeps
            # two-column resumes from coming out interleaved.
            text = (page.get_text(sort=True) or "").strip()
            if text:
                pages.append((index, text))
    return pages


def count_pdf_pages(file_path: str | Path) -> int:
    """Return the number of pages in a PDF file."""
    with pymupdf.open(Path(file_path)) as doc:
        return doc.page_count


def extract_text_from_pdf(file_path: str | Path) -> str:
    """Extract concatenated text from all pages of a PDF file."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF file not found: {path}")

    with pymupdf.open(path) as doc:
        pages_text = [page.get_text(sort=True) for page in doc]

    return "".join(pages_text).strip()
