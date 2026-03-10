from __future__ import annotations

from typing import Iterable, Sequence
import logging

import gspread
from gspread.exceptions import WorksheetNotFound
from gspread.utils import rowcol_to_a1
from google.oauth2.service_account import Credentials

from .config import GoogleSheetsSettings

_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]


class GoogleSheetsClient:
    """Wrapper around gspread that handles reading locations and writing leads."""

    def __init__(self, settings: GoogleSheetsSettings, logger: logging.Logger | None = None) -> None:
        self._settings = settings
        self._logger = logger or logging.getLogger(__name__)

        if not settings.credentials_file.exists():
            raise FileNotFoundError(
                f"Google service account file '{settings.credentials_file}' not found."
            )

        credentials = Credentials.from_service_account_file(
            str(settings.credentials_file), scopes=_SCOPES
        )
        self._client = gspread.authorize(credentials)
        self._spreadsheet = self._client.open_by_key(settings.spreadsheet_id)

    def _find_worksheet(self, title: str) -> gspread.Worksheet:
        for worksheet in self._spreadsheet.worksheets():
            if worksheet.title.lower() == title.lower():
                return worksheet
        raise WorksheetNotFound(f"Worksheet '{title}' not found in spreadsheet")

    def fetch_locations(self, sheet_name: str | None = None) -> tuple[list[tuple[str, str | None]], str]:
        target_name = (sheet_name or self._settings.zip_codes_sheet_name).strip()
        worksheet = self._find_worksheet(target_name)
        values = worksheet.get(self._settings.zip_codes_range)
        locations: list[tuple[str, str | None]] = []
        for row in values:
            if not row:
                continue
            location = row[0].strip()
            if not location:
                continue
            country = None
            if len(row) > 1 and row[1].strip():
                country = row[1].strip().upper()
            locations.append((location, country))
        if not locations:
            self._logger.warning("No locations found in worksheet '%s'", worksheet.title)
        return locations, worksheet.title

    def create_leads_worksheet(
        self,
        requested_title: str,
        headers: Sequence[str],
        rows: Iterable[Sequence[str]],
    ) -> str:
        rows_list = [list(row) for row in rows]
        unique_title = self._generate_unique_title(requested_title)
        total_rows = max(len(rows_list) + 1, 100)
        total_cols = max(len(headers), 10)

        worksheet = self._spreadsheet.add_worksheet(
            title=unique_title,
            rows=total_rows,
            cols=total_cols,
        )

        data = [list(headers)] + rows_list
        range_end = rowcol_to_a1(len(data), len(headers))
        worksheet.update(f"A1:{range_end}", data, value_input_option="RAW")

        self._logger.info("Created worksheet '%s' with %s leads", unique_title, len(rows_list))
        return unique_title

    def _generate_unique_title(self, base_title: str) -> str:
        base = (base_title or "Leads").strip()
        base = base[:100].strip() or "Leads"
        existing_titles = [ws.title for ws in self._spreadsheet.worksheets()]
        existing_lower = {title.lower() for title in existing_titles}

        if base.lower() not in existing_lower:
            return base

        counter = 2
        while True:
            suffix = f" ({counter})"
            max_len = 100 - len(suffix)
            truncated = base[:max_len].rstrip()
            candidate = f"{truncated}{suffix}"
            if candidate.lower() not in existing_lower:
                return candidate
            counter += 1