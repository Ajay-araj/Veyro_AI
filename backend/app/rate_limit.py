"""Simple in-memory, per-IP rate limit for endpoints that call an AI provider.

Each of these requests spends Groq/Gemini quota, so anyone who can reach the API
could otherwise use it up. This limiter lives in one process: with several
Uvicorn workers each worker counts separately. Set RATE_LIMIT_PER_MINUTE=0 to
turn it off.
"""

from __future__ import annotations

from collections import defaultdict, deque
import os
import threading
import time
from typing import Deque, Dict

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

# POST paths that make one or more AI calls.
AI_PATH_PREFIXES = (
    "/chat",
    "/agent/chat",
    "/tools/",
    "/analyze-resume/",
    "/jobs/search",
    "/jobs/recommendations",
    "/applications/draft",
    "/voice/transcribe",
)

WINDOW_SECONDS = 60.0


def _limit_from_env() -> int:
    try:
        return max(0, int(os.getenv("RATE_LIMIT_PER_MINUTE", "20")))
    except ValueError:
        return 20


class AIRateLimitMiddleware(BaseHTTPMiddleware):
    """Reject AI requests from one client IP beyond a per-minute limit with HTTP 429."""

    def __init__(self, app, limit_per_minute: int | None = None) -> None:
        super().__init__(app)
        self.limit = _limit_from_env() if limit_per_minute is None else limit_per_minute
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    async def dispatch(self, request: Request, call_next):
        if (
            self.limit > 0
            and request.method == "POST"
            and request.url.path.startswith(AI_PATH_PREFIXES)
        ):
            client_ip = request.client.host if request.client else "unknown"
            now = time.monotonic()
            with self._lock:
                hits = self._hits[client_ip]
                while hits and now - hits[0] > WINDOW_SECONDS:
                    hits.popleft()
                if len(hits) >= self.limit:
                    retry_after = int(WINDOW_SECONDS - (now - hits[0])) + 1
                    return JSONResponse(
                        status_code=429,
                        content={
                            "detail": (
                                f"Too many AI requests. Limit is {self.limit} per minute; "
                                f"try again in {retry_after} s."
                            )
                        },
                        headers={"Retry-After": str(retry_after)},
                    )
                hits.append(now)
        return await call_next(request)
