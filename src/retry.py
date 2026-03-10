from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar
import logging
import time


_T = TypeVar("_T")


class RetryLimitExceeded(Exception):
    """Raised when the retry limit is exhausted."""


def exponential_backoff_delay(retry_count: int, max_retries: int, initial_delay_seconds: float) -> float:
    """Computes the delay before the next retry using exponential backoff."""
    if retry_count >= max_retries:
        raise RetryLimitExceeded("Maximum retry attempts exceeded")

    delay = initial_delay_seconds * (2 ** retry_count)
    logging.debug("Waiting for %s seconds before retry #%s", delay, retry_count + 1)
    return delay


def with_retries(
    operation: Callable[..., _T],
    *,
    max_retries: int,
    initial_delay_seconds: float,
    retry_exceptions: tuple[type[BaseException], ...],
    logger: logging.Logger | None = None,
    on_retry: Callable[[int, BaseException, float], None] | None = None,
    **operation_kwargs: Any,
) -> _T:
    """Runs the given operation with exponential backoff retries."""
    attempts = 0
    while True:
        try:
            return operation(**operation_kwargs)
        except retry_exceptions as error:  # type: ignore[misc]
            if attempts >= max_retries:
                if logger:
                    logger.error("Retry limit reached after %s attempts", attempts + 1)
                raise

            delay = exponential_backoff_delay(attempts, max_retries, initial_delay_seconds)
            if logger:
                logger.warning(
                    "Attempt %s failed with %s; retrying in %.2f seconds",
                    attempts + 1,
                    error,
                    delay,
                )
            if on_retry:
                on_retry(attempts, error, delay)
            time.sleep(delay)
            attempts += 1