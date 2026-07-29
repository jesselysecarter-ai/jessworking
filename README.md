# Alumni Networking App — Foundation

## Setup

1. `python -m venv .venv && source .venv/bin/activate`
2. `pip install -r requirements.txt`
3. `cp .env.example .env` and fill in `ANTHROPIC_API_KEY`
4. `uvicorn app.main:app --reload`
5. Open http://localhost:8000/companies

## Running tests

`pytest -v`

No live Anthropic API calls are made in the test suite — extraction is mocked at the `app.extraction._call_claude` boundary.

## What's here

This is the Foundation sub-project: SQLite schema, company management, and
screenshot-based alumni ingestion with human review before anything commits
to the database. See `docs/superpowers/specs/2026-07-29-foundation-db-screenshot-ingestion-design.md`
for the full design and the list of sub-projects planned on top of this
(ranking engine, outreach generation, application tracking, blind-spot
analysis, job posting surfacing).
