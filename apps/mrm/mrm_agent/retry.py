"""Retries for model calls: the specialists run in parallel, so rate limits are expected."""

from __future__ import annotations

import random
import time
from collections.abc import Callable

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_RETRYABLE_NAMES = ("TooManyRequests", "ResourceExhausted", "TemporarilyUnavailable",
                    "InternalError", "DeadlineExceeded", "BadGateway", "ServiceUnavailable")


def is_retryable(error: Exception) -> bool:
    status = getattr(error, "status_code", None) or getattr(
        getattr(error, "response", None), "status_code", None)
    if status in RETRYABLE_STATUS:
        return True
    return type(error).__name__ in _RETRYABLE_NAMES or "429" in str(error)[:200]


def with_retries(complete: Callable[[list[dict]], str], *, max_retries: int = 5,
                 base_delay: float = 1.0, max_delay: float = 20.0,
                 sleep: Callable[[float], None] = time.sleep) -> Callable[[list[dict]], str]:
    """Wrap ``complete`` so a retryable failure is retried with jittered exponential backoff."""
    def wrapped(messages: list[dict]) -> str:
        for attempt in range(max_retries + 1):
            try:
                return complete(messages)
            except Exception as e:
                if attempt == max_retries or not is_retryable(e):
                    raise
                sleep(min(max_delay, base_delay * 2 ** attempt) * (0.5 + random.random() / 2))
        raise AssertionError("unreachable")
    return wrapped
