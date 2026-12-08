"""Voice and language routes backed by Sarvam AI."""

import asyncio
import base64
import json
import logging
import time
from typing import Optional
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, WebSocket, status
from fastapi.concurrency import run_in_threadpool
from starlette.websockets import WebSocketDisconnect

from app import auth
from app.services import sarvam

logger = logging.getLogger("veyro.voice")

router = APIRouter(prefix="/voice", tags=["voice"])
# Live dictation is a WebSocket: it signs in with a token in its first message,
# so it is mounted without the HTTP sign-in dependency the other routes use.
dictate_router = APIRouter(prefix="/voice", tags=["voice"])

_MAX_AUDIO_BYTES = 10 * 1024 * 1024  # about 30 s of compressed speech is far below this

_DICTATE_URL = "wss://api.sarvam.ai/v2/dictate/ws"
_DICTATE_PARAMS = {
    "model": "dictate-v1",
    "language_code": "auto",  # Sarvam detects the language as you speak
    "mode": "transcribe",  # keep each language in its own script
    "endpointing": "vad",
    "encoding": "linear16",
    "sample_rate": "16000",
}
_MAX_DICTATION_S = 180  # cap one dictation at 3 minutes
_FINISH_WAIT_S = 15  # after "end", wait this long for Sarvam's last words
_FORWARDED = {"transcript.partial", "transcript.final", "dictation.final", "error", "session.end"}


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


def _language(code: Optional[str]) -> Optional[str]:
    """Sarvam's detected language as a chat language code such as hi-IN."""
    if not code:
        return None
    code = str(code).strip()
    if "-" not in code:
        code = f"{code}-IN"
    return code if code in sarvam.LANGUAGES else None


async def _connect_upstream():
    """Open Sarvam's streaming dictation socket (replaced in tests)."""
    from websockets.asyncio.client import connect

    url = f"{_DICTATE_URL}?{urlencode(_DICTATE_PARAMS)}"
    return await connect(
        url,
        additional_headers={"api-subscription-key": sarvam._api_key()},
        open_timeout=10,
        max_size=2**20,
    )


async def _close(ws: WebSocket, message: str) -> None:
    try:
        await ws.send_json({"event": "error", "message": message, "is_fatal": True})
        await ws.close()
    except Exception:  # the browser may already be gone
        pass


@dictate_router.websocket("/dictate")
async def dictate(ws: WebSocket) -> None:
    """Relay live dictation between the browser and Sarvam.

    Browser to here: first {"token": "..."}; then binary frames of 16 kHz mono
    16-bit PCM; then {"event": "end"} when the person stops.
    Here to browser: transcript.partial / transcript.final / dictation.final
    events with text and language_code, then session.end.
    """
    await ws.accept()
    try:
        hello = await asyncio.wait_for(ws.receive_json(), timeout=10)
        await run_in_threadpool(auth.user_id_for_token, (hello or {}).get("token"))
    except HTTPException as exc:
        await _close(ws, str(exc.detail))
        return
    except (asyncio.TimeoutError, ValueError, AttributeError, KeyError, WebSocketDisconnect):
        await _close(ws, "Dictation could not start. Please try again.")
        return

    if not sarvam.is_configured():
        await _close(ws, "Voice needs a Sarvam AI key. Open Settings to see how to add it.")
        return
    try:
        upstream = await _connect_upstream()
    except Exception as exc:
        logger.warning("Could not open Sarvam dictation: %s", type(exc).__name__)
        await _close(ws, "Couldn't reach Sarvam's dictation service. Try again shortly.")
        return

    async def browser_to_sarvam() -> str:
        started = time.monotonic()
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return "gone"
            if time.monotonic() - started > _MAX_DICTATION_S:
                await upstream.send(json.dumps({"event": "end"}))
                return "end"
            audio = message.get("bytes")
            if audio:
                await upstream.send(json.dumps({
                    "event": "audio_input",
                    "audio": base64.b64encode(audio).decode("ascii"),
                }))
                continue
            try:
                event = json.loads(message.get("text") or "{}").get("event")
            except (ValueError, AttributeError):
                continue
            if event == "end":
                await upstream.send(json.dumps({"event": "end"}))
                return "end"

    # Sarvam's auto-detect writes Indian languages in English letters
    # ("Enikku joli venam"), so each finished sentence is checked here: its
    # language is detected from the text and it is rewritten in that script.
    # Once a sentence was (say) Malayalam, the next one's live words are
    # converted as they arrive too.
    send_lock = asyncio.Lock()
    state = {"lang": None, "pending": None, "worker": None}
    finished_turns: set = set()
    converted: dict = {}

    async def send(payload: dict) -> None:
        async with send_lock:
            await ws.send_json(payload)

    async def native(text: str, lang: str) -> str:
        return await run_in_threadpool(sarvam.transliterate, text, lang)

    async def finish_sentence(text: str, lang: Optional[str]) -> tuple:
        """(text in its own script, language) for a finished sentence."""
        if not text.strip() or sarvam.needs_detection(text):
            return text, lang  # empty, or already in a native script
        if text in converted:
            return converted[text]
        result = (text, "en-IN")
        try:
            detected = await run_in_threadpool(sarvam.detect_language, text)
            if detected and detected != "en-IN":
                result = (await native(text, detected), detected)
        except sarvam.SarvamError as exc:
            logger.info("Dictation script check skipped: %s", exc)
            result = (text, lang)
        converted[text] = result
        state["lang"] = result[1] if result[1] and result[1] != "en-IN" else None
        return result

    async def live_converter() -> None:
        """Convert the newest partial (only the newest: older ones are stale)."""
        while state["pending"] is not None:
            turn, text, lang = state["pending"]
            state["pending"] = None
            try:
                text = await native(text, lang)
            except sarvam.SarvamError:
                lang = None
            if turn not in finished_turns:
                await send({"event": "transcript.partial", "utterance_idx": turn,
                            "text": text, "language_code": lang})
        state["worker"] = None

    async def sarvam_to_browser() -> None:
        async for raw in upstream:
            try:
                data = json.loads(raw)
            except (TypeError, ValueError):
                continue
            event = data.get("event") or data.get("type")
            if event not in _FORWARDED:
                continue
            if event == "error" and not data.get("is_fatal", True):
                logger.info("Dictation notice: %s", data.get("message"))
                continue
            out = {"event": event}
            turn = data.get("utterance_idx")
            if turn is not None:
                out["utterance_idx"] = turn
            text = data.get("text") or ""
            lang = _language(data.get("language_code"))

            if event == "transcript.partial" and state["lang"] and text.strip() \
                    and not sarvam.needs_detection(text):
                state["pending"] = (turn, text, state["lang"])
                if state["worker"] is None:
                    state["worker"] = asyncio.create_task(live_converter())
                continue
            if event in ("transcript.final", "dictation.final"):
                finished_turns.add(turn)
                text, lang = await finish_sentence(text, lang)
            if "text" in data:
                out["text"] = text
            if lang:
                out["language_code"] = lang
            if event == "error":
                out["message"] = data.get("message") or "Dictation failed."
                out["is_fatal"] = True
            await send(out)
            if event in ("session.end", "error"):
                return

    sending = asyncio.create_task(browser_to_sarvam())
    receiving = asyncio.create_task(sarvam_to_browser())
    try:
        done, _ = await asyncio.wait({sending, receiving}, return_when=asyncio.FIRST_COMPLETED)
        if sending in done and sending.exception() is None and sending.result() == "end":
            # The person stopped: let Sarvam finish the last words.
            await asyncio.wait({receiving}, timeout=_FINISH_WAIT_S)
    except Exception as exc:
        logger.warning("Dictation relay stopped: %s", type(exc).__name__)
    finally:
        tasks = [t for t in (sending, receiving, state["worker"]) if t is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await upstream.close()
        except Exception:
            pass
        try:
            await ws.close()
        except Exception:
            pass
