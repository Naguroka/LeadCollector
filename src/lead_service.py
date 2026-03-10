from __future__ import annotations

from dataclasses import dataclass
import logging
import re

from gspread.exceptions import WorksheetNotFound

from .config import Settings
from .google_sheets_client import GoogleSheetsClient
from .lead_collector import LeadCollector
from .yelp_client import YelpClient

_INVALID_SHEET_CHARS = re.compile(r"[\\/:?*\[\]]")


@dataclass(frozen=True)
class LeadCollectionResult:
    count: int
    worksheet_title: str | None
    location_sheet: str


def _format_worksheet_title(keyword: str) -> str:
    base = keyword.strip()
    if not base:
        base = "Leads"
    base = _INVALID_SHEET_CHARS.sub("", base)
    base = " ".join(base.split())
    title = f"{base} Leads" if not base.lower().endswith("leads") else base
    title = title[:100].strip()
    return title or "Leads"


def collect_leads(
    keyword: str,
    settings: Settings,
    logger: logging.Logger,
    *,
    zip_sheet: str | None = None,
) -> LeadCollectionResult:
    """Collects leads for a keyword and persists them to a new Google Sheets tab."""
    sheets_client = GoogleSheetsClient(settings.google_sheets, logger=logger)
    try:
        locations, sheet_title = sheets_client.fetch_locations(zip_sheet)
    except WorksheetNotFound as error:
        target = (zip_sheet or settings.google_sheets.zip_codes_sheet_name).strip()
        raise RuntimeError(
            f"Location worksheet '{target}' was not found in the spreadsheet."
        ) from error

    if not locations:
        raise RuntimeError(
            f"Worksheet '{sheet_title}' does not contain any locations."
        )

    yelp_client = YelpClient(settings.yelp, settings.retry, logger=logger)
    collector = LeadCollector(yelp_client, sheets_client, logger=logger)

    logger.info(
        "Collecting leads for '%s' across %s locations from sheet '%s'",
        keyword,
        len(locations),
        sheet_title,
    )
    leads = collector.run(keyword, locations)
    if not leads:
        logger.info("No leads found for '%s'", keyword)
        return LeadCollectionResult(count=0, worksheet_title=None, location_sheet=sheet_title)

    worksheet_title = _format_worksheet_title(keyword)
    created_title = collector.persist_leads(leads, worksheet_title)
    logger.info(
        "Persisted %s leads to worksheet '%s'",
        len(leads),
        created_title,
    )
    return LeadCollectionResult(
        count=len(leads),
        worksheet_title=created_title,
        location_sheet=sheet_title,
    )