from __future__ import annotations

import argparse
import logging
import sys

from .config import SettingsLoader, SettingsError
from .lead_service import collect_leads


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Collect business leads from Yelp Fusion and write them to Google Sheets",
    )
    parser.add_argument(
        "--query",
        "-q",
        help="Business keyword to search for (e.g. 'coffee shop', 'Chipotle')",
    )
    parser.add_argument(
        "--settings",
        default="settings.ini",
        help="Path to the settings.ini file",
    )
    parser.add_argument(
        "--zips",
        help="Worksheet name containing the location list to use",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable debug logging for troubleshooting",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("lead-collector")

    try:
        settings = SettingsLoader(args.settings).load()
    except (FileNotFoundError, SettingsError) as error:
        logger.error("%s", error)
        return 1

    query = args.query
    interactive = args.query is None
    if not query:
        try:
            query = input("Enter the type of business to search for: ").strip()
        except KeyboardInterrupt:
            print()
            return 1

    if not query:
        logger.error("A business search term is required")
        return 1

    location_sheet = args.zips
    if location_sheet is None and interactive:
        try:
            user_input = input(
                "Enter the worksheet name for locations (leave blank for default): "
            ).strip()
        except KeyboardInterrupt:
            print()
            return 1
        if user_input:
            location_sheet = user_input

    try:
        result = collect_leads(query, settings, logger, zip_sheet=location_sheet)
    except Exception as error:  # pragma: no cover - runtime errors already logged downstream
        logger.error("Failed to collect leads: %s", error)
        return 1

    if result.count == 0:
        logger.info(
            "Finished. No leads found using location sheet '%s'.",
            result.location_sheet,
        )
    else:
        logger.info(
            "Finished. %s leads written to worksheet '%s' (locations from '%s').",
            result.count,
            result.worksheet_title,
            result.location_sheet,
        )
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())