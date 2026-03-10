# LeadCollector

An automated lead collection pipeline that scrapes business data from the Yelp API, stores it in Google Sheets, and provides a Discord bot interface for managing and monitoring the collection process.

## Features

- Automated business lead scraping from the Yelp Fusion API using zip code based searches
- Direct integration with Google Sheets for storing and organizing collected leads
- Discord bot interface for controlling the collector remotely and viewing results
- Configurable retry logic with exponential backoff for API rate limiting
- Batch processing with customizable search limits per zip code
- Duplicate detection to prevent redundant entries

## Tech Stack

- Python 3.10+
- Yelp Fusion API
- Google Sheets API (via service account)
- Discord.py
- ConfigParser for settings management

## Prerequisites

- Python 3.10 or higher
- A Yelp Fusion API key (obtain from [Yelp Developers](https://www.yelp.com/developers))
- A Google Cloud service account with Google Sheets API enabled
- A Discord bot token (from the [Discord Developer Portal](https://discord.com/developers/applications))

## Installation

1. Clone this repository:
```bash
git clone https://github.com/Naguroka/LeadCollector.git
cd LeadCollector
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

3. Set up your configuration:
   - Copy `settings.example.ini` to `settings.ini`
   - Copy `credentials.example.json` to your own Google service account JSON file
   - Fill in all required API keys and configuration values

## Usage

**Run the lead collector directly:**
```bash
python -m src.main
```

**Run via the Discord bot:**
```bash
python run_discord_bot.bat
```

Or on Windows, use the provided batch files:
- `run_lead_collector.bat` to start the collector
- `run_discord_bot.bat` to start the Discord bot interface

## Configuration

All configuration is managed through `settings.ini`. See `settings.example.ini` for the full template.

| Section | Key | Description |
|---|---|---|
| yelp | api_key | Your Yelp Fusion API key |
| yelp | max_results_per_zip | Maximum leads to collect per zip code |
| google_sheets | credentials_file | Path to your Google service account JSON |
| google_sheets | spreadsheet_id | Target Google Sheets spreadsheet ID |
| discord | token | Your Discord bot token |
| retry | max_retries | Number of retry attempts on API failure |

## Project Structure

```
LeadCollector/
  src/
    config.py           # Configuration loader
    lead_collector.py   # Core scraping logic
    lead_service.py     # Lead processing service
    yelp_client.py      # Yelp API client
    google_sheets_client.py  # Google Sheets integration
    discord_bot.py      # Discord bot interface
    retry.py            # Retry logic with backoff
    main.py             # Entry point
  settings.example.ini  # Configuration template
  credentials.example.json  # Google credentials template
  requirements.txt      # Python dependencies
```