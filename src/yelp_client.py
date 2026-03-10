from __future__ import annotations

from typing import Iterator
import logging
import requests

from .config import YelpSettings, RetrySettings
from .retry import with_retries


class YelpApiError(Exception):
    """Raised when the Yelp API responds with an error status."""


class YelpRateLimitError(YelpApiError):
    """Raised when the Yelp API rate limit is exceeded."""


class YelpTransientError(YelpApiError):
    """Raised for retryable server-side Yelp errors."""


class YelpUnavailableForBusiness(YelpApiError):
    """Raised when Yelp cannot return details for a business."""


class YelpClient:
    """Wrapper around the Yelp Fusion API search and business detail endpoints."""

    _BASE_URL = "https://api.yelp.com/v3"

    def __init__(
        self,
        settings: YelpSettings,
        retry_settings: RetrySettings,
        logger: logging.Logger | None = None,
    ) -> None:
        self._settings = settings
        self._retry = retry_settings
        self._logger = logger or logging.getLogger(__name__)
        self._session = requests.Session()
        self._session.headers.update({
            "Authorization": f"Bearer {settings.api_key}",
            "Accept": "application/json",
        })

    def iter_businesses(
        self,
        keyword: str,
        location: str,
        country: str | None = None,
    ) -> Iterator[dict]:
        """Yields raw Yelp business search results for the provided parameters."""
        fetched = 0
        offset = 0
        max_results = max(self._settings.max_results_per_zip, 0)

        while True:
            if max_results and fetched >= max_results:
                return

            remaining = max_results - fetched if max_results else self._settings.search_limit
            limit = min(self._settings.search_limit, remaining) if max_results else self._settings.search_limit

            params = {
                "term": keyword,
                "location": location,
                "limit": limit,
                "offset": offset,
            }
            if country:
                params["country"] = country

            response = self._request("GET", "/businesses/search", params=params)
            businesses = response.get("businesses", [])
            if not businesses:
                return

            for business in businesses:
                yield business
                fetched += 1
                if max_results and fetched >= max_results:
                    return

            total = response.get("total", 0)
            offset += len(businesses)
            if offset >= total:
                return

    def get_business_details(self, business_id: str) -> dict:
        """Fetches detailed business information (phone, address, etc.)."""

        def _operation() -> dict:
            return self._request("GET", f"/businesses/{business_id}")

        try:
            return with_retries(
                _operation,
                max_retries=self._retry.max_retries,
                initial_delay_seconds=self._retry.initial_delay_seconds,
                retry_exceptions=(requests.RequestException, YelpTransientError, YelpRateLimitError),
                logger=self._logger,
            )
        except YelpUnavailableForBusiness as error:
            self._logger.debug(
                "Details unavailable for Yelp business %s: %s", business_id, error
            )
            return {}

    def _request(self, method: str, path: str, params: dict | None = None) -> dict:
        url = f"{self._BASE_URL}{path}"

        def _operation() -> dict:
            response = self._session.request(method, url, params=params, timeout=15)

            if response.status_code == 429:
                raise YelpRateLimitError("Yelp API rate limit exceeded")

            if response.status_code >= 500:
                raise YelpTransientError(f"Yelp API error {response.status_code}")

            if response.status_code >= 400:
                message = response.text
                code: str | None = None
                try:
                    payload = response.json()
                except ValueError:
                    payload = {}
                else:
                    error_info = payload.get("error", {})
                    description = error_info.get("description")
                    code = error_info.get("code")
                    if description:
                        message = description
                    elif code:
                        message = code

                if code == "UNAVAILABLE_FOR_BUSINESS":
                    raise YelpUnavailableForBusiness(message or "Business details unavailable")

                raise YelpApiError(f"Yelp API request failed: {message or response.status_code}")

            try:
                return response.json()
            except ValueError as exc:  # pragma: no cover - unexpected JSON
                raise YelpApiError("Yelp API returned invalid JSON") from exc

        return with_retries(
            _operation,
            max_retries=self._retry.max_retries,
            initial_delay_seconds=self._retry.initial_delay_seconds,
            retry_exceptions=(requests.RequestException, YelpTransientError, YelpRateLimitError),
            logger=self._logger,
        )