"""Sarvam AI client: speech-to-text for dictation and translation for replies.

Needs SARVAM_API_KEY in backend/.env. Docs: https://docs.sarvam.ai
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Tuple

import requests

from app.env import env_value

logger = logging.getLogger("veyro.sarvam")

_BASE_URL = "https://api.sarvam.ai"
_STT_MODEL = "saaras:v4"
_TRANSLATE_MODEL = "sarvam-translate:v1"
_TRANSLATE_CHUNK = 1800  # sarvam-translate:v1 accepts up to 2000 characters
_TIMEOUT = 30.0

# Languages offered in the app (Sarvam supports more).
LANGUAGES: Dict[str, str] = {
    "en-IN": "English",
    "hi-IN": "हिन्दी (Hindi)",
    "bn-IN": "বাংলা (Bengali)",
    "ta-IN": "தமிழ் (Tamil)",
    "te-IN": "తెలుగు (Telugu)",
    "kn-IN": "ಕನ್ನಡ (Kannada)",
    "ml-IN": "മലയാളം (Malayalam)",
    "mr-IN": "मराठी (Marathi)",
    "gu-IN": "ગુજરાતી (Gujarati)",
    "pa-IN": "ਪੰਜਾਬੀ (Punjabi)",
    "od-IN": "ଓଡ଼ିଆ (Odia)",
    "ur-IN": "اردو (Urdu)",
}


class SarvamError(Exception):
    """Sarvam is not configured or the request failed."""


def _api_key() -> str:
    return env_value("SARVAM_API_KEY")


def is_configured() -> bool:
    return bool(_api_key())


def _headers() -> Dict[str, str]:
    key = _api_key()
    if not key:
        raise SarvamError("Sarvam AI is not configured. Add SARVAM_API_KEY to backend/.env.")
    return {"api-subscription-key": key}


def _raise_for(response: requests.Response, action: str) -> None:
    if response.status_code < 400:
        return
    detail = ""
    try:
        body = response.json()
        detail = str(body.get("error", {}).get("message") or body.get("message") or body)[:200]
    except ValueError:
        detail = response.text[:200]
    if response.status_code in (401, 403):
        raise SarvamError("Sarvam rejected the API key. Check SARVAM_API_KEY in backend/.env.")
    raise SarvamError(f"Sarvam {action} failed ({response.status_code}): {detail}")


def transcribe(
    audio: bytes,
    filename: str,
    content_type: str,
    language_code: Optional[str] = None,
) -> Tuple[str, Optional[str]]:
    """Turn recorded speech into text in the spoken language.

    Returns (transcript, detected language code). language_code None or
    "unknown" lets Sarvam detect the language.
    """
    if not audio:
        raise SarvamError("The recording is empty.")
    # Browsers label recordings "audio/webm;codecs=opus"; Sarvam only accepts
    # the bare type ("audio/webm"), so drop the parameters.
    mime = (content_type or "").split(";", 1)[0].strip().lower() or "audio/webm"
    try:
        response = requests.post(
            f"{_BASE_URL}/speech-to-text",
            headers=_headers(),
            files={"file": (filename or "speech.webm", audio, mime)},
            data={
                "model": _STT_MODEL,
                "mode": "transcribe",
                "language_code": language_code if language_code in LANGUAGES else "unknown",
            },
            timeout=_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise SarvamError(f"Could not reach Sarvam ({type(exc).__name__}).") from exc
    _raise_for(response, "speech-to-text")
    data = response.json()
    return (data.get("transcript") or "").strip(), data.get("language_code")


def _chunks(text: str, size: int = _TRANSLATE_CHUNK) -> List[str]:
    """Split on paragraph, then line, then sentence boundaries to stay under the limit."""
    pieces: List[str] = []
    current = ""
    for para in text.split("\n"):
        candidate = f"{current}\n{para}" if current else para
        if len(candidate) <= size:
            current = candidate
            continue
        if current:
            pieces.append(current)
        while len(para) > size:
            cut = para.rfind(". ", 0, size)
            cut = cut + 1 if cut > 0 else size
            pieces.append(para[:cut])
            para = para[cut:].lstrip()
        current = para
    if current:
        pieces.append(current)
    return pieces


def translate(text: str, source: str, target: str) -> str:
    """Translate text between English and an Indian language."""
    if not text.strip() or source == target:
        return text
    out: List[str] = []
    for piece in _chunks(text):
        if not piece.strip():
            out.append(piece)
            continue
        try:
            response = requests.post(
                f"{_BASE_URL}/translate",
                headers={**_headers(), "Content-Type": "application/json"},
                json={
                    "input": piece,
                    "source_language_code": source,
                    "target_language_code": target,
                    "model": _TRANSLATE_MODEL,
                },
                timeout=_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise SarvamError(f"Could not reach Sarvam ({type(exc).__name__}).") from exc
        _raise_for(response, "translation")
        out.append(response.json().get("translated_text") or "")
    return "\n".join(out)


def needs_detection(text: str) -> bool:
    """True if the text has letters outside Latin script (Devanagari, Tamil, ...)."""
    return any(ch.isalpha() and ord(ch) > 0x024F for ch in text or "")


def transliterate(text: str, target: str) -> str:
    """Write romanized text (e.g. "Enikku joli venam") in the target language's script."""
    try:
        response = requests.post(
            f"{_BASE_URL}/transliterate",
            headers={**_headers(), "Content-Type": "application/json"},
            json={
                "input": text[:1000],
                "source_language_code": "en-IN",
                "target_language_code": target,
            },
            timeout=_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise SarvamError(f"Could not reach Sarvam ({type(exc).__name__}).") from exc
    _raise_for(response, "transliteration")
    return response.json().get("transliterated_text") or text


def detect_language(text: str) -> Optional[str]:
    """Language code of typed text, e.g. "ta-IN", or None if unknown or not offered."""
    try:
        response = requests.post(
            f"{_BASE_URL}/text-lid",
            headers={**_headers(), "Content-Type": "application/json"},
            json={"input": text[:1000]},
            timeout=_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise SarvamError(f"Could not reach Sarvam ({type(exc).__name__}).") from exc
    _raise_for(response, "language detection")
    code = response.json().get("language_code")
    return code if code in LANGUAGES else None
