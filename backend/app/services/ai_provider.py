"""Unified AI provider interface with Groq primary and Gemini fallback."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import time
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
import groq
import httpx2
import requests

# Load backend/.env if present without overriding explicit process env vars.
_BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(_BACKEND_DIR / ".env")

logger = logging.getLogger("veyro.ai_provider")

RECOVERABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
AUTH_STATUS_CODES = {401, 403}
INVALID_REQUEST_STATUS_CODES = {400, 404, 422}

# Phrases providers use when the requested model is retired or unknown. A missing
# model is a configuration problem on one provider, not a bad request, so the
# other provider can still answer it.
_MODEL_UNAVAILABLE_KEYWORDS = (
    "model_not_found",
    "model_decommissioned",
    "decommissioned",
    "does not exist",
    "is not found for api version",
    "no longer supported",
    "has been deprecated",
)

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

_AUTH_ERROR_KEYWORDS = (
    "api key",
    "api_key",
    "unauthorized",
    "authentication",
    "invalid key",
    "permission denied",
    "forbidden",
)


@dataclass(frozen=True)
class AIResponse:
    """Normalized AI completion result."""

    text: str
    provider: str
    model: str


class AIProviderError(Exception):
    """Base error raised by an AI provider."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        recoverable: bool,
        status_code: Optional[int] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.message = message
        self.recoverable = recoverable
        self.status_code = status_code
        self.cause = cause


class RecoverableAIError(AIProviderError):
    """Temporary outage, rate limit, server error, or timeout eligible for fallback."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        status_code: Optional[int] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(
            provider,
            message,
            recoverable=True,
            status_code=status_code,
            cause=cause,
        )


class NonRecoverableAIError(AIProviderError):
    """Authentication, invalid request, or configuration error that must not fall back."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        status_code: Optional[int] = None,
        cause: Optional[Exception] = None,
    ) -> None:
        super().__init__(
            provider,
            message,
            recoverable=False,
            status_code=status_code,
            cause=cause,
        )


class AllProvidersFailedError(Exception):
    """Controlled error raised when primary and fallback providers both fail."""

    def __init__(self, message: str, errors: Optional[List[AIProviderError]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.errors = errors or []


class AIProvider(ABC):
    """Common interface for AI text generation providers."""

    name: str
    model: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if the provider has credentials configured."""

    @abstractmethod
    def generate(
        self,
        prompt: str,
        *,
        system_instruction: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> AIResponse:
        """Generate text for the given prompt and optional system instruction."""


def _extract_status_code(exc: Exception) -> Optional[int]:
    """Extract an HTTP status code from SDK or HTTP client exceptions if available."""
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int) and 100 <= val <= 599:
            return val
    response = getattr(exc, "response", None)
    if response is not None:
        status = getattr(response, "status_code", None)
        if isinstance(status, int) and 100 <= status <= 599:
            return status
    return None


def _is_auth_message(message: str) -> bool:
    """Return True if an error message indicates an authentication/key failure."""
    lowered = message.lower()
    return any(keyword in lowered for keyword in _AUTH_ERROR_KEYWORDS)


def _is_model_unavailable_message(message: str) -> bool:
    """Return True if an error message says the requested model is retired or unknown."""
    lowered = message.lower()
    if any(keyword in lowered for keyword in _MODEL_UNAVAILABLE_KEYWORDS):
        return True
    return "model" in lowered and "not found" in lowered


def _model_unavailable_error(provider: str, model: str, status_code: Optional[int], exc: Exception) -> "RecoverableAIError":
    logger.error(
        "%s model '%s' is unavailable (retired or unknown). Update the model setting in backend/.env.",
        provider,
        model,
    )
    return RecoverableAIError(
        provider,
        f"{provider} model '{model}' is unavailable (HTTP {status_code}).",
        status_code=status_code,
        cause=exc,
    )


def _classify_http_error(
    provider: str,
    status_code: Optional[int],
    exc: Exception,
) -> AIProviderError:
    """Classify an HTTP/API error into recoverable vs non-recoverable."""
    safe_summary = f"{type(exc).__name__}"
    if status_code is not None:
        safe_summary += f" (HTTP {status_code})"

    detail_text = str(exc)
    if status_code in AUTH_STATUS_CODES or _is_auth_message(detail_text):
        return NonRecoverableAIError(
            provider,
            f"{provider} authentication failed ({safe_summary}).",
            status_code=status_code,
            cause=exc,
        )

    if status_code in INVALID_REQUEST_STATUS_CODES:
        return NonRecoverableAIError(
            provider,
            f"{provider} rejected an invalid request ({safe_summary}).",
            status_code=status_code,
            cause=exc,
        )

    if status_code in RECOVERABLE_STATUS_CODES:
        return RecoverableAIError(
            provider,
            f"{provider} temporarily unavailable ({safe_summary}).",
            status_code=status_code,
            cause=exc,
        )

    return NonRecoverableAIError(
        provider,
        f"{provider} request failed ({safe_summary}).",
        status_code=status_code,
        cause=exc,
    )


def create_gemini_client(api_key: Optional[str] = None) -> Optional[genai.Client]:
    """Create a google-genai Client when an API key is available."""
    resolved_key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()
    if not resolved_key:
        return None
    return genai.Client(api_key=resolved_key)


class GeminiProvider(AIProvider):
    """Secondary/fallback AI provider powered by Google Gemini via google-genai."""

    name = "gemini"

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        client: Optional[genai.Client] = None,
        default_timeout: float = 30.0,
    ) -> None:
        self._api_key = (
            api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
        ).strip()
        self.model = (
            model if model is not None else os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        ).strip() or DEFAULT_GEMINI_MODEL
        self.default_timeout = default_timeout
        self._client = client

    @property
    def client(self) -> Optional[genai.Client]:
        """Lazily initialize and return the underlying genai.Client."""
        if self._client is None and self._api_key:
            self._client = genai.Client(api_key=self._api_key)
        return self._client

    def is_configured(self) -> bool:
        """Return True if a client instance or GEMINI_API_KEY is available."""
        return self._client is not None or bool(self._api_key)

    def generate(
        self,
        prompt: str,
        *,
        system_instruction: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> AIResponse:
        if not prompt or not prompt.strip():
            raise NonRecoverableAIError(self.name, "Prompt must not be empty.")

        active_client = self.client
        if active_client is None:
            raise NonRecoverableAIError(
                self.name,
                "GEMINI_API_KEY is not configured.",
                status_code=401,
            )

        effective_timeout = timeout if timeout is not None else self.default_timeout
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "input": prompt,
            "timeout": effective_timeout,
        }
        if system_instruction:
            kwargs["system_instruction"] = system_instruction

        try:
            interaction = active_client.interactions.create(**kwargs)
        except (TimeoutError, httpx2.TimeoutException, requests.exceptions.Timeout) as exc:
            raise RecoverableAIError(
                self.name,
                f"Gemini request timed out after {effective_timeout}s.",
                status_code=408,
                cause=exc,
            ) from exc
        except (
            ConnectionError,
            httpx2.TransportError,
            requests.exceptions.ConnectionError,
        ) as exc:
            raise RecoverableAIError(
                self.name,
                f"Gemini connection error ({type(exc).__name__}).",
                cause=exc,
            ) from exc
        except genai_errors.ServerError as exc:
            status_code = _extract_status_code(exc) or 503
            raise RecoverableAIError(
                self.name,
                f"Gemini server error (HTTP {status_code}).",
                status_code=status_code,
                cause=exc,
            ) from exc
        except (genai_errors.ClientError, genai_errors.APIError) as exc:
            status_code = _extract_status_code(exc)
            if status_code in (400, 404) and _is_model_unavailable_message(str(exc)):
                raise _model_unavailable_error(self.name, self.model, status_code, exc) from exc
            raise _classify_http_error(self.name, status_code, exc) from exc
        except Exception as exc:
            # Handle google.genai._interactions adapter exceptions by name/status
            exc_name = type(exc).__name__
            status_code = _extract_status_code(exc)
            if "Timeout" in exc_name:
                raise RecoverableAIError(
                    self.name,
                    f"Gemini request timed out ({exc_name}).",
                    status_code=408,
                    cause=exc,
                ) from exc
            if "Connection" in exc_name:
                raise RecoverableAIError(
                    self.name,
                    f"Gemini connection error ({exc_name}).",
                    cause=exc,
                ) from exc
            if "Authentication" in exc_name or "PermissionDenied" in exc_name:
                raise NonRecoverableAIError(
                    self.name,
                    f"Gemini authentication failed ({exc_name}).",
                    status_code=status_code or 401,
                    cause=exc,
                ) from exc
            if ("BadRequest" in exc_name or "NotFound" in exc_name) and _is_model_unavailable_message(str(exc)):
                raise _model_unavailable_error(self.name, self.model, status_code, exc) from exc
            if "BadRequest" in exc_name or "NotFound" in exc_name or "Unprocessable" in exc_name:
                raise NonRecoverableAIError(
                    self.name,
                    f"Gemini rejected invalid request ({exc_name}).",
                    status_code=status_code or 400,
                    cause=exc,
                ) from exc
            if "RateLimit" in exc_name or "InternalServer" in exc_name or status_code is not None:
                raise _classify_http_error(self.name, status_code, exc) from exc
            # An error type raised from inside the Gemini SDK that isn't handled
            # above (for example one added in a newer SDK release) is treated as a
            # temporary provider failure, so it falls back instead of becoming a
            # raw 500. Errors from our own code are still raised as they are.
            if type(exc).__module__.startswith("google."):
                logger.exception("Unrecognised Gemini SDK error %s", exc_name)
                raise RecoverableAIError(
                    self.name,
                    f"Gemini request failed ({exc_name}).",
                    status_code=status_code,
                    cause=exc,
                ) from exc
            raise

        output_text = getattr(interaction, "output_text", None)
        if not output_text or not str(output_text).strip():
            raise RecoverableAIError(
                self.name,
                "Gemini returned an empty response.",
            )

        return AIResponse(
            text=str(output_text).strip(),
            provider=self.name,
            model=self.model,
        )


class GroqProvider(AIProvider):
    """Primary AI provider powered by the official Groq Python SDK."""

    name = "groq"

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        client: Optional[groq.Groq] = None,
        default_timeout: float = 30.0,
    ) -> None:
        self._api_key = (
            api_key if api_key is not None else os.getenv("GROQ_API_KEY", "")
        ).strip()
        self.model = (
            model if model is not None else os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL)
        ).strip() or DEFAULT_GROQ_MODEL
        self.default_timeout = default_timeout
        self._client = client

    @property
    def client(self) -> Optional[groq.Groq]:
        """Lazily initialize and return the underlying groq.Groq client."""
        if self._client is None and self._api_key:
            # max_retries=0: the SDK would otherwise retry timeouts, 429s and 5xx
            # twice, tripling the wait before the fallback provider is tried.
            self._client = groq.Groq(
                api_key=self._api_key,
                timeout=self.default_timeout,
                max_retries=0,
            )
        return self._client

    def is_configured(self) -> bool:
        """Return True if a client instance or GROQ_API_KEY is available."""
        return self._client is not None or bool(self._api_key)

    def generate(
        self,
        prompt: str,
        *,
        system_instruction: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> AIResponse:
        if not prompt or not prompt.strip():
            raise NonRecoverableAIError(self.name, "Prompt must not be empty.")

        active_client = self.client
        if active_client is None:
            raise NonRecoverableAIError(
                self.name,
                "GROQ_API_KEY is not configured.",
                status_code=401,
            )

        effective_timeout = timeout if timeout is not None else self.default_timeout
        messages: List[Dict[str, str]] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        try:
            extra: Dict[str, Any] = {}
            if "gpt-oss" in self.model:
                # A reasoning model: keep its thinking short and leave room for the
                # answer, or it can spend everything on thinking and return nothing.
                extra = {"reasoning_effort": "low", "max_completion_tokens": 8192}
            completion = active_client.chat.completions.create(
                model=self.model,
                messages=messages,
                timeout=effective_timeout,
                extra_body=extra or None,
            )
        except (groq.APITimeoutError, TimeoutError) as exc:
            raise RecoverableAIError(
                self.name,
                f"Groq request timed out after {effective_timeout}s.",
                status_code=408,
                cause=exc,
            ) from exc
        except (groq.APIConnectionError, ConnectionError) as exc:
            raise RecoverableAIError(
                self.name,
                f"Groq connection error ({type(exc).__name__}).",
                cause=exc,
            ) from exc
        except groq.RateLimitError as exc:
            status_code = _extract_status_code(exc) or 429
            raise RecoverableAIError(
                self.name,
                f"Groq rate limit exceeded (HTTP {status_code}).",
                status_code=status_code,
                cause=exc,
            ) from exc
        except groq.InternalServerError as exc:
            status_code = _extract_status_code(exc) or 503
            raise RecoverableAIError(
                self.name,
                f"Groq server error (HTTP {status_code}).",
                status_code=status_code,
                cause=exc,
            ) from exc
        except (groq.AuthenticationError, groq.PermissionDeniedError) as exc:
            status_code = _extract_status_code(exc) or 401
            raise NonRecoverableAIError(
                self.name,
                f"Groq authentication failed (HTTP {status_code}).",
                status_code=status_code,
                cause=exc,
            ) from exc
        except (groq.BadRequestError, groq.NotFoundError) as exc:
            status_code = _extract_status_code(exc) or 400
            if _is_model_unavailable_message(str(exc)):
                raise _model_unavailable_error(self.name, self.model, status_code, exc) from exc
            raise NonRecoverableAIError(
                self.name,
                f"Groq rejected an invalid request (HTTP {status_code}).",
                status_code=status_code,
                cause=exc,
            ) from exc
        except groq.UnprocessableEntityError as exc:
            status_code = _extract_status_code(exc) or 422
            raise NonRecoverableAIError(
                self.name,
                f"Groq rejected an invalid request (HTTP {status_code}).",
                status_code=status_code,
                cause=exc,
            ) from exc
        except groq.APIStatusError as exc:
            status_code = _extract_status_code(exc)
            raise _classify_http_error(self.name, status_code, exc) from exc
        except groq.APIError as exc:
            raise RecoverableAIError(
                self.name,
                f"Groq API failure ({type(exc).__name__}).",
                cause=exc,
            ) from exc

        choices = getattr(completion, "choices", None) or []
        first_message = getattr(choices[0], "message", None) if choices else None
        content = getattr(first_message, "content", None)
        if not content or not str(content).strip():
            finish = getattr(choices[0], "finish_reason", None) if choices else None
            raise RecoverableAIError(
                self.name,
                f"Groq returned an empty response (finish_reason={finish}).",
            )

        return AIResponse(
            text=str(content).strip(),
            provider=self.name,
            model=self.model,
        )


class AIService:
    """Coordinates primary AI requests with controlled fallback on recoverable failures."""

    def __init__(
        self,
        *,
        providers: Optional[Dict[str, AIProvider]] = None,
        primary_name: Optional[str] = None,
        fallback_name: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> None:
        default_timeout = timeout
        if default_timeout is None:
            raw_timeout = os.getenv("AI_TIMEOUT_SECONDS", "30").strip()
            try:
                default_timeout = float(raw_timeout)
            except ValueError:
                default_timeout = 30.0

        self.timeout = default_timeout
        self.primary_name = (
            primary_name
            if primary_name is not None
            else os.getenv("AI_PRIMARY_PROVIDER", "groq")
        ).strip().lower() or "groq"
        self.fallback_name = (
            fallback_name
            if fallback_name is not None
            else os.getenv("AI_FALLBACK_PROVIDER", "gemini")
        ).strip().lower()

        if providers is not None:
            self.providers = providers
        else:
            self.providers = {
                "gemini": GeminiProvider(default_timeout=self.timeout),
                "groq": GroqProvider(default_timeout=self.timeout),
            }

    def _get_fallback(self) -> Optional[AIProvider]:
        if self.fallback_name and self.fallback_name != self.primary_name:
            return self.providers.get(self.fallback_name)
        return None

    def get_status(self) -> Dict[str, Any]:
        """Return non-sensitive provider configuration status for diagnostics/UI."""
        return {
            "primary_provider": self.primary_name,
            "fallback_provider": self.fallback_name or None,
            "providers": {
                name: {
                    "configured": provider.is_configured(),
                    "model": provider.model,
                }
                for name, provider in self.providers.items()
            },
        }

    def generate(
        self,
        prompt: str,
        *,
        system_instruction: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> AIResponse:
        """Execute AI generation using primary provider with fallback on recoverable errors."""
        primary = self.providers.get(self.primary_name)
        if primary is None:
            raise NonRecoverableAIError(
                self.primary_name,
                f"Configured primary provider '{self.primary_name}' is not supported.",
            )

        effective_timeout = timeout if timeout is not None else self.timeout

        if not primary.is_configured():
            fallback = self._get_fallback()
            if fallback is not None and fallback.is_configured():
                logger.warning(
                    "Primary provider=%s has no API key; using fallback provider=%s.",
                    primary.name,
                    fallback.name,
                )
                return fallback.generate(
                    prompt,
                    system_instruction=system_instruction,
                    timeout=effective_timeout,
                )

        try:
            try:
                response = primary.generate(
                    prompt,
                    system_instruction=system_instruction,
                    timeout=effective_timeout,
                )
            except RecoverableAIError as first_err:
                # "Overloaded" (503) and dropped connections usually pass in a moment:
                # try the main model once more before switching to the backup.
                if first_err.status_code not in (None, 500, 502, 503, 504):
                    raise
                logger.warning(
                    "Primary provider=%s hiccup (status=%s); retrying once.",
                    first_err.provider,
                    first_err.status_code,
                )
                time.sleep(1.5)
                response = primary.generate(
                    prompt,
                    system_instruction=system_instruction,
                    timeout=effective_timeout,
                )
            logger.info(
                "AI request succeeded using primary provider=%s model=%s",
                response.provider,
                response.model,
            )
            return response
        except NonRecoverableAIError as primary_err:
            logger.error(
                "Primary provider=%s failed with non-recoverable error (status=%s): %s",
                primary_err.provider,
                primary_err.status_code,
                primary_err.message,
            )
            raise
        except RecoverableAIError as primary_err:
            logger.warning(
                "Primary provider=%s failed recoverably (status=%s): %s",
                primary_err.provider,
                primary_err.status_code,
                primary_err.message,
            )

            fallback = self._get_fallback()
            if fallback is None or not fallback.is_configured():
                logger.error(
                    "Fallback provider=%s is unavailable or unconfigured after primary failure.",
                    self.fallback_name or "none",
                )
                raise AllProvidersFailedError(
                    "Primary AI service is temporarily unavailable and fallback provider is not configured.",
                    errors=[primary_err],
                ) from primary_err

            logger.info("Attempting fallback provider=%s model=%s", fallback.name, fallback.model)
            try:
                fallback_response = fallback.generate(
                    prompt,
                    system_instruction=system_instruction,
                    timeout=effective_timeout,
                )
                logger.info(
                    "AI request succeeded using fallback provider=%s model=%s",
                    fallback_response.provider,
                    fallback_response.model,
                )
                return fallback_response
            except AIProviderError as fallback_err:
                logger.error(
                    "Fallback provider=%s also failed (status=%s): %s",
                    fallback_err.provider,
                    fallback_err.status_code,
                    fallback_err.message,
                )
                raise AllProvidersFailedError(
                    "AI services are temporarily unavailable. Both primary and fallback providers failed.",
                    errors=[primary_err, fallback_err],
                ) from fallback_err


def resolve_ai_service(ai_or_client: Any) -> AIService:
    """Adapt an AIService or legacy genai.Client into a unified AIService."""
    if isinstance(ai_or_client, AIService):
        return ai_or_client
    return AIService(
        providers={
            "gemini": GeminiProvider(client=ai_or_client),
            "groq": GroqProvider(),
        },
        primary_name="gemini",
        fallback_name="groq",
    )


def get_ai_service() -> AIService:
    """Create a configured AIService instance from environment settings."""
    return AIService()
