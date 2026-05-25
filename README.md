# AI Policy Job Watcher

A small Python watcher for AI policy, safety, fellowship, public-sector, think-tank, and frontier-lab opportunities.

It checks configured source pages, extracts candidate links, scores keyword matches, records already-seen opportunities in SQLite, and writes a daily Markdown report.

## Quick Start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python FindAJob.py
```

Reports are written to `reports/YYYY-MM-DD.md`.

## Configure Sources

Edit `sources.yaml` to add or remove organizations. Each source supports:

- `name`: display name
- `url`: page to check
- `category`: fellowship, public-sector, think-tank, frontier-lab, nonprofit, or jobs
- `priority`: ranking boost from 1 to 5
- `keywords`: terms that identify relevant roles

## Run Options

```powershell
python FindAJob.py --limit 30
python FindAJob.py --sources sources.yaml --db seen_jobs.sqlite --report-dir reports
```

If your local Python setup cannot validate HTTPS certificates, you can run:

```powershell
python FindAJob.py --no-verify-ssl
```

## Roadmap

- Add dedicated parsers for Greenhouse, Lever, Workday, and SF careers pages.
- Add email, Slack, or Telegram alerts.
- Add Windows Task Scheduler instructions.
- Add tests for scoring, deduplication, and parsing.
- Add GitHub Actions scheduled run support.
