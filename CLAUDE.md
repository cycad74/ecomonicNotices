# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Automated financial market data scraping and AI-powered PDF report summarization system, designed for Korean business intelligence. Scrapers capture heatmaps/charts from Finviz, StockCharts, and Investing.com; a summarizer uses the Claude API to produce Korean-language summaries of uploaded PDF reports.

## Setup

```bash
pip install playwright anthropic pymupdf flask apscheduler python-dotenv
playwright install chromium
```

Create a `.env` file in the project root:
```
ANTHROPIC_API_KEY=your_key_here
```

## Running

| Task | Command |
|------|---------|
| Web admin UI (scheduler + monitoring) | `python admin.py` → http://localhost:5000 |
| Summarize PDFs in `input_reports/` | `python summarize_reports.py` |
| Run a single scraper directly | `python scrape_sp500.py` |

There are no tests, linters, or build steps.

## Architecture

### Scrapers (`scrape_*.py`)

Seven independent scripts, each targeting a specific data source:

| Script | Source | Data |
|--------|--------|------|
| `scrape_sp500.py` | Finviz | S&P 500 & Nasdaq heatmaps |
| `scrape_forex.py` | Finviz | Forex overview chart |
| `scrape_futures.py` | Finviz | Futures market data |
| `scrape_sox.py` | StockCharts | 14+ charts: SOX, VIX, USD, treasuries, oil, gold |
| `scrape_commodities.py` | Investing.com | Commodities futures table |
| `scrape_cpiYoy.py` | Investing.com | CPI year-over-year chart |
| `scrape_investing.py` | Investing.com | Major market indices |

**Common scraper pattern:** Each uses Playwright async API → takes screenshots or scrapes DOM → base64-encodes images → writes a timestamped HTML file to `output/`. Cookie/consent dialogs are handled per-site. Image filtering thresholds: `MIN_IMG_WIDTH=150`, `MIN_IMG_HEIGHT=100`, `MIN_IMG_BYTES=15360`.

### Report Summarizer (`summarize_reports.py`)

Reads PDFs from `input_reports/`, extracts text and images with PyMuPDF (`fitz`), then calls the Claude API to generate Korean-language summaries. Large documents (> 150K chars) are chunked and each chunk summarized separately, followed by a synthesis step. Output is HTML + PDF in `output/`.

### Admin UI (`admin.py` + `templates/admin.html`)

Flask server (port 5000) with APScheduler (timezone: `Asia/Seoul`). Discovers all `scrape_*.py` files automatically, allows configuring cron schedules (day_of_week, hour, minute) via the web UI, and runs them as subprocesses. State is persisted in `schedules.json` and `run_log.json` (capped at 200 entries).

## Key Constraints

- Scheduler timezone is hardcoded to `Asia/Seoul` in `admin.py`.
- Claude API calls in `summarize_reports.py` use chunked context — `MAX_TEXT_LENGTH = 150000` chars.
- All scrapers are async (`asyncio`); run them with `asyncio.run(main())`.
- Output filenames are daily-timestamped, so re-running a scraper on the same day overwrites that day's file.