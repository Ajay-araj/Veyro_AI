"""The person's IP address and browser for the current request.

Some job feeds (Careerjet) must be told who the search is for. A small ASGI
middleware records it in a context variable; sync routes run in a thread pool
that copies the context, so the job search can read it.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Tuple

# (ip, user agent); empty outside a request.
current_client: ContextVar[Tuple[str, str]] = ContextVar("current_client", default=("", ""))


class ClientInfoMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        # Behind a host's proxy (Render, Railway) the visitor is the first forwarded address.
        forwarded = headers.get(b"x-forwarded-for", b"").decode("latin-1").split(",")[0].strip()
        client = scope.get("client") or ("", 0)
        ip = forwarded or (client[0] if client else "")
        agent = headers.get(b"user-agent", b"").decode("latin-1")[:300]
        token = current_client.set((ip, agent))
        try:
            await self.app(scope, receive, send)
        finally:
            current_client.reset(token)
