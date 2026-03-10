from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import configparser


class SettingsError(Exception):
    """Raised when the settings file is missing required keys."""


@dataclass(frozen=True)
class RetrySettings:
    max_retries: int
    initial_delay_seconds: float


@dataclass(frozen=True)
class YelpSettings:
    api_key: str
    max_results_per_zip: int
    search_limit: int


@dataclass(frozen=True)
class GoogleSheetsSettings:
    credentials_file: Path
    spreadsheet_id: str
    zip_codes_sheet_name: str
    zip_codes_range: str
    output_sheet_name: str

    @property
    def spreadsheet_url(self) -> str:
        return f"https://docs.google.com/spreadsheets/d/{self.spreadsheet_id}"


@dataclass(frozen=True)
class DiscordSettings:
    token: str
    guild_id: int | None


@dataclass(frozen=True)
class Settings:
    yelp: YelpSettings
    google_sheets: GoogleSheetsSettings
    retry: RetrySettings
    discord: DiscordSettings | None = None


class SettingsLoader:
    """Loads strongly-typed settings from an INI configuration file."""

    def __init__(self, path: str | Path = "settings.ini") -> None:
        self.path = Path(path)

    def load(self) -> Settings:
        if not self.path.exists():
            raise FileNotFoundError(
                f"Settings file '{self.path}' was not found. Create it from settings.ini.example."
            )

        parser = configparser.ConfigParser()
        parser.read(self.path, encoding="utf-8")

        try:
            yelp = YelpSettings(
                api_key=parser["yelp"]["api_key"],
                max_results_per_zip=parser.getint("yelp", "max_results_per_zip", fallback=200),
                search_limit=parser.getint("yelp", "search_limit", fallback=50),
            )

            credentials_entry = parser["google_sheets"]["credentials_file"]
            credentials_path = Path(credentials_entry).expanduser()
            if not credentials_path.is_absolute():
                credentials_path = (self.path.parent / credentials_path).resolve()

            google_sheets = GoogleSheetsSettings(
                credentials_file=credentials_path,
                spreadsheet_id=parser["google_sheets"]["spreadsheet_id"],
                zip_codes_sheet_name=parser.get("google_sheets", "zip_codes_sheet_name", fallback="ZipCodes"),
                zip_codes_range=parser.get("google_sheets", "zip_codes_range", fallback="A:A"),
                output_sheet_name=parser.get("google_sheets", "output_sheet_name", fallback="Leads"),
            )
            retry = RetrySettings(
                max_retries=parser.getint("retry", "max_retries", fallback=5),
                initial_delay_seconds=parser.getfloat("retry", "initial_delay_seconds", fallback=1.0),
            )
        except KeyError as exc:
            section = exc.args[0]
            raise SettingsError(f"Missing required section/key in settings.ini: {section}") from exc

        if yelp.search_limit <= 0 or yelp.search_limit > 50:
            raise SettingsError("yelp.search_limit must be between 1 and 50 (Yelp API limit)")

        discord_settings: DiscordSettings | None = None
        if "discord" in parser:
            token = parser["discord"].get("token", "").strip()
            guild_id_raw = parser["discord"].get("guild_id", "").strip()
            guild_id: int | None = None
            if guild_id_raw:
                try:
                    guild_id = int(guild_id_raw)
                except ValueError as exc:
                    raise SettingsError(
                        "discord.guild_id must be an integer if provided"
                    ) from exc
            if token:
                discord_settings = DiscordSettings(token=token, guild_id=guild_id)

        return Settings(
            yelp=yelp,
            google_sheets=google_sheets,
            retry=retry,
            discord=discord_settings,
        )