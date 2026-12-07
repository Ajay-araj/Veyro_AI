"""Extract structured user career memories from chat messages."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Union

from google import genai

from app.services.ai_provider import AIService, resolve_ai_service

logger = logging.getLogger("veyro.memory_extractor")

_EXTRACTION_SYSTEM_PROMPT = (
    "You extract long-term career-relevant facts about the user from a single message. "
    "Return ONLY a JSON array of objects, each with 'category' (e.g. 'skill', 'career_goal', "
    "'education', 'experience', 'interest') and 'memory' (a concise third-person or factual phrase). "
    "Only extract facts the user states plainly about themself right now. Skip anything "
    "hypothetical, wished for, asked about, or role-played (for example 'what if I learned Rust', "
    "'pretend I worked at Google'). If no such facts are present, return []."
)

_HYPOTHETICAL_PATTERN = re.compile(
    r"\b(what if|if i|suppose|supposing|imagine|pretend|hypothetical(?:ly)?|"
    r"let'?s say|role ?play|act as|should i|could i|would i|can i)\b"
)
_FIRST_PERSON_PATTERN = re.compile(r"\b(i|i'm|im|i've|ive|i'd|my|me|myself)\b")


def looks_like_self_statement(message: str) -> bool:
    """Return True if a chat message plausibly states a fact about the user.

    Questions and hypotheticals are skipped, which keeps "what if I learned
    Rust?" from being saved as a skill and saves an LLM call on most messages.
    """
    text = (message or "").strip().lower()
    if not text or text.endswith("?"):
        return False
    if _HYPOTHETICAL_PATTERN.search(text):
        return False
    return bool(_FIRST_PERSON_PATTERN.search(text))


def _parse_memory_json(raw_text: str) -> List[Dict[str, str]]:
    """Parse JSON array of {category, memory} from model output."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        array_match = re.search(r"\[.*\]", cleaned, re.DOTALL)
        if not array_match:
            return []
        try:
            parsed = json.loads(array_match.group(0))
        except json.JSONDecodeError:
            return []

    if not isinstance(parsed, list):
        return []

    items: List[Dict[str, str]] = []
    for entry in parsed:
        if not isinstance(entry, dict):
            continue
        category = str(entry.get("category", "")).strip()
        memory = str(entry.get("memory", "")).strip()
        if category and memory:
            items.append({"category": category[:100], "memory": memory})
    return items


def extract_memories(
    client: Union[AIService, genai.Client, Any],
    message: str,
) -> List[Dict[str, str]]:
    """Extract career memories from a user message using the AI service."""
    if not message or not message.strip():
        return []

    service = resolve_ai_service(client)
    prompt = f"User message:\n{message.strip()}\n\nReturn JSON array only:"
    response = service.generate(prompt, system_instruction=_EXTRACTION_SYSTEM_PROMPT)
    return _parse_memory_json(response.text)
