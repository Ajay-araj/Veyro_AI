"""Voice and language routes backed by Sarvam AI."""

from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status

from app.services import sarvam

router = APIRouter(prefix="/voice", tags=["voice"])

_MAX_AUDIO_BYTES = 10 * 1024 * 1024  # about 30 s of compressed speech is far below this


@router.get("/languages")
def languages() -> dict:
    """Languages offered in the chat, and whether Sarvam is configured."""
    return {
        "configured": sarvam.is_configured(),
        "languages": [{"code": code, "name": name} for code, name in sarvam.LANGUAGES.items()],
    }


@router.post("/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    language: Optional[str] = Form(default=None),
) -> dict:
    """Turn a short recording (under 30 s) into text in the spoken language."""
    audio = await file.read(_MAX_AUDIO_BYTES + 1)
    if len(audio) > _MAX_AUDIO_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Recording is too long. Keep it under 30 seconds.",
        )
    try:
        text, detected = sarvam.transcribe(
            audio, file.filename or "speech.webm", file.content_type or "audio/webm", language
        )
    except sarvam.SarvamError as exc:
        code = (
            status.HTTP_503_SERVICE_UNAVAILABLE
            if not sarvam.is_configured()
            else status.HTTP_502_BAD_GATEWAY
        )
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    return {"transcript": text, "language_code": detected}
