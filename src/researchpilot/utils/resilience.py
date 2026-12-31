"""One retry policy for individual Gemini and Tavily requests."""

import math
import time
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
import requests
from tavily.errors import ForbiddenError, InvalidAPIKeyError, UsageLimitExceededError
from tavily.errors import TimeoutError as TavilyTimeout

from . import config


class DeadlineExceeded(RuntimeError):
    def __init__(self):
        super().__init__("Research deadline exceeded.")


# Each worker runs exactly one search. All its LangGraph threads share this limit.
deadline: float | None = None


def remaining() -> float:
    if deadline is None:
        return math.inf
    seconds = deadline - time.monotonic()
    if seconds < 0.001:
        raise DeadlineExceeded()
    return seconds


def _retry_after(exc: Exception) -> float:
    response = getattr(exc, "response", None)
    header = getattr(response, "headers", {}).get("Retry-After")
    if header:
        try:
            return max(0, float(header))
        except ValueError:
            try:
                return max(0, parsedate_to_datetime(header).timestamp() - time.time())
            except TypeError, ValueError, OverflowError:
                pass
    # Gemini may return google.rpc.RetryInfo instead of an HTTP header.
    details = getattr(exc, "details", None)
    if isinstance(details, dict):
        error = details.get("error", details)
        if isinstance(error, dict) and isinstance(error.get("details"), list):
            for item in error["details"]:
                if isinstance(item, dict) and "retryDelay" in item:
                    try:
                        return max(0, float(str(item["retryDelay"]).removesuffix("s")))
                    except ValueError:
                        continue
    return 0


def failure_kind(exc: Exception) -> str:
    """Classify nested SDK and graph errors without returning provider messages."""
    for _ in range(10):
        if isinstance(exc, DeadlineExceeded):
            return "deadline"
        response = getattr(exc, "response", None)
        code = getattr(response, "status_code", None) or getattr(exc, "code", None)
        if isinstance(exc, (InvalidAPIKeyError, ForbiddenError)) or code in (401, 403):
            return "auth"
        if isinstance(exc, UsageLimitExceededError):
            # Tavily may report both exhausted credits and short rate limits as 429.
            reason = str(exc).lower()
            if "rate limit" in reason or "too many requests" in reason:
                return "rate"
            return "quota"
        if code == 429:
            detail = f"{exc} {getattr(exc, 'details', '')}".lower()
            if isinstance(response, requests.Response):
                detail += response.text.lower()
            permanent = (
                "perday",
                "per day",
                "daily",
                "monthly",
                "billing",
                "limit: 0",
                "insufficient_quota",
                "quota exhausted",
                "usage limit",
                "out of credits",
            )
            if any(marker in detail for marker in permanent):
                return "quota"
            if (
                "quota" in detail
                and not _retry_after(exc)
                and "perminute" not in detail
            ):
                return "quota"
            return "rate"
        if code in (408, 500, 502, 503, 504):
            return "temporary"
        if isinstance(exc, requests.exceptions.SSLError):
            return "failure"
        if isinstance(
            exc,
            (
                TimeoutError,
                ConnectionError,
                TavilyTimeout,
                requests.Timeout,
                requests.ConnectionError,
                httpx.TimeoutException,
                httpx.NetworkError,
            ),
        ):
            return "network"
        if not isinstance(exc.__cause__, Exception):
            break
        exc = exc.__cause__
    return "failure"


def _delay(exc: Exception, attempt: int) -> float:
    delay = float(2**attempt)
    for _ in range(10):
        delay = max(delay, _retry_after(exc))
        if not isinstance(exc.__cause__, Exception):
            break
        exc = exc.__cause__
    return delay


def call_api[T](request: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Retry only the failing request. Every attempt consumes the same budget."""
    limit = config.setting("API_TIMEOUT", config.API_TIMEOUT)
    attempts = config.setting("MAX_ATTEMPTS", config.MAX_ATTEMPTS, maximum=10)
    attempt = 1
    while True:
        timeout = min(limit, remaining())
        try:
            result = request(*args, **kwargs, timeout=timeout)
        except Exception as exc:
            remaining()
            if attempt >= attempts or failure_kind(exc) not in {
                "network",
                "temporary",
                "rate",
            }:
                raise
            delay = _delay(exc, attempt)
            if delay >= remaining():
                raise DeadlineExceeded() from exc
            time.sleep(delay)
            attempt += 1
        else:
            remaining()
            return result
