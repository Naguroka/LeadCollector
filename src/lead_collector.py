from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable
from urllib.parse import unquote
import logging
import re
import requests

try:
    import cloudscraper
except ModuleNotFoundError:  # pragma: no cover - optional dependency
    cloudscraper = None

from .yelp_client import YelpClient, YelpApiError
from .google_sheets_client import GoogleSheetsClient


@dataclass
class Lead:
    place_id: str
    business_name: str
    formatted_address: str
    phone_number: str
    business_website: str
    yelp_url: str
    rating: str
    user_ratings_total: str
    source_area: str

    def as_row(self) -> list[str]:
        return [
            self.business_name,
            self.formatted_address,
            self.phone_number,
            self.business_website or "N/A",
            self.yelp_url,
            self.rating,
            self.user_ratings_total,
            self.place_id,
            self.source_area,
        ]


class LeadCollector:
    """Coordinates Yelp discovery and Google Sheets persistence."""

    OUTPUT_HEADERS = [
        "Business Name",
        "Address",
        "Phone",
        "Website",
        "Yelp URL",
        "Rating",
        "User Ratings",
        "Business ID",
        "Location Searched",
    ]

    _WEBSITE_REDIRECT_PATTERN = re.compile(r'/biz_redir\?url=([^"&]+)')

    def __init__(
        self,
        yelp_client: YelpClient,
        sheets_client: GoogleSheetsClient,
        logger: logging.Logger | None = None,
    ) -> None:
        self._yelp = yelp_client
        self._sheets = sheets_client
        self._logger = logger or logging.getLogger(__name__)
        self._http = self._build_html_session()
        self._website_cache: dict[str, str] = {}

    def _build_html_session(self) -> requests.Session:
        if cloudscraper is not None:
            session = cloudscraper.create_scraper()
            self._logger.debug("Using cloudscraper for Yelp website extraction")
        else:
            session = requests.Session()
            self._logger.debug(
                "cloudscraper not installed; falling back to requests for website extraction"
            )
        session.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
                "Referer": "https://www.yelp.com/",
            }
        )
        return session

    def run(self, keyword: str, areas: Iterable[tuple[str, str | None]]) -> list[Lead]:
        leads: list[Lead] = []
        seen_business_ids: set[str] = set()

        for location, country in areas:
            area_display = f"{location} ({country})" if country else location
            self._logger.info("Searching for '%s' in %s", keyword, area_display)
            try:
                businesses_iter = self._yelp.iter_businesses(keyword, location, country)
                for business in businesses_iter:
                    business_id = business.get("id")
                    if not business_id:
                        self._logger.debug("Skipping business without ID in %s", area_display)
                        continue

                    if business_id in seen_business_ids:
                        self._logger.debug("Already processed business %s; skipping duplicate", business_id)
                        continue

                    try:
                        details = self._yelp.get_business_details(business_id)
                    except YelpApiError as error:
                        self._logger.warning(
                            "Skipping business %s (%s) due to Yelp error: %s",
                            business.get("name", business_id),
                            business_id,
                            error,
                        )
                        continue

                    lead = self._build_lead(business, details, area_display)
                    leads.append(lead)
                    seen_business_ids.add(business_id)
                    self._logger.debug(
                        "Collected lead: %s (%s)",
                        lead.business_name,
                        lead.place_id,
                    )
            except YelpApiError as error:
                self._logger.warning(
                    "Skipping location %s due to Yelp error: %s",
                    area_display,
                    error,
                )
                continue

        return leads

    def persist_leads(self, leads: list[Lead], worksheet_title: str) -> str:
        if not leads:
            self._logger.info("No leads collected; nothing to persist")
            return ""

        rows = [lead.as_row() for lead in leads]
        return self._sheets.create_leads_worksheet(worksheet_title, headers=self.OUTPUT_HEADERS, rows=rows)

    def _build_lead(self, business: dict, details: dict, area_display: str) -> Lead:
        phone = (
            details.get("display_phone")
            or details.get("phone")
            or business.get("display_phone")
            or business.get("phone")
            or ""
        )

        display_address = (
            details.get("location", {}).get("display_address")
            or business.get("location", {}).get("display_address")
            or []
        )
        address = ", ".join(part for part in display_address if part)

        business_website = self._extract_business_website(business, details)
        yelp_url = details.get("url") or business.get("url") or ""

        rating = str(details.get("rating", business.get("rating", "")))
        user_ratings_total = str(details.get("review_count", business.get("review_count", "")))

        return Lead(
            place_id=details.get("id", business.get("id", "")),
            business_name=details.get("name", business.get("name", "")),
            formatted_address=address,
            phone_number=phone,
            business_website=business_website,
            yelp_url=yelp_url,
            rating=rating,
            user_ratings_total=user_ratings_total,
            source_area=area_display,
        )

    def _extract_business_website(self, business: dict, details: dict) -> str:
        for container in (details.get("attributes"), business.get("attributes")):
            if not isinstance(container, dict):
                continue
            for key in ("business_url", "website", "business_website", "business_site", "websites"):
                value = container.get(key)
                if value:
                    website = self._normalize_website_value(value)
                    if website:
                        self._logger.debug(
                            "Found website for %s via Yelp attributes: %s",
                            details.get("id") or business.get("id"),
                            website,
                        )
                        return website
            general_info = container.get("general_info")
            if isinstance(general_info, dict):
                website = self._normalize_website_value(general_info.get("website"))
                if website:
                    self._logger.debug(
                        "Found website for %s via general_info: %s",
                        details.get("id") or business.get("id"),
                        website,
                    )
                    return website

        yelp_url = details.get("url") or business.get("url")
        website = self._scrape_business_website(yelp_url)
        if website:
            self._logger.debug(
                "Scraped website for %s from Yelp page", details.get("id") or business.get("id")
            )
        else:
            self._logger.debug(
                "Website unavailable for %s", details.get("id") or business.get("id")
            )
        return website

    @staticmethod
    def _normalize_website_value(value: object) -> str:
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item.strip():
                    return item.strip()
        return ""

    def _scrape_business_website(self, yelp_url: str | None) -> str:
        if not yelp_url:
            return ""

        candidate_urls: list[str] = []
        if "?" in yelp_url:
            candidate_urls.append(yelp_url.split("?", 1)[0])
        candidate_urls.append(yelp_url)

        for candidate in candidate_urls:
            if candidate in self._website_cache:
                cached = self._website_cache[candidate]
                if cached:
                    return cached

            try:
                response = self._http.get(candidate, timeout=15)
                response.raise_for_status()
            except requests.RequestException as error:
                self._logger.debug("Failed to retrieve Yelp page %s: %s", candidate, error)
                self._website_cache[candidate] = ""
                continue

            match = self._WEBSITE_REDIRECT_PATTERN.search(response.text)
            if not match:
                self._logger.debug("No website redirect found in Yelp page %s", candidate)
                self._website_cache[candidate] = ""
                continue

            encoded_url = match.group(1)
            website = unquote(encoded_url)
            self._website_cache[candidate] = website
            self._website_cache[yelp_url] = website
            return website

        return ""