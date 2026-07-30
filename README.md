# Alumni Networking App — Foundation + Ranking Engine

## Setup

1. `python -m venv .venv && source .venv/bin/activate`
2. `pip install -r requirements.txt`
3. `cp .env.example .env` and fill in `ANTHROPIC_API_KEY`
4. `uvicorn app.main:app --reload`
5. Open http://localhost:8000/companies

## Running tests

`python -m pytest -v`

No live Anthropic API calls are made in the test suite — extraction is mocked at the
`app.extraction._call_claude` boundary, and company scoring is mocked at the
`app.scoring._call_claude_research` boundary.

## What's here

This is the Foundation sub-project plus the Ranking Engine built on top of it:

- **Foundation**: SQLite schema, company management, and screenshot-based alumni
  ingestion with human review before anything commits to the database.
- **Ranking Engine**: `/resume` lets you save a plain-text resume that Claude uses
  to judge company fit. `/rankings` shows companies ranked by a weighted score
  (fit, stability/growth, brand equity); scores are researched on-demand via Claude
  web search and refreshed roughly weekly (companies with no score, or a score older
  than 7 days, are re-scored the next time `/rankings` is loaded). Weights are
  adjustable from the rankings page and persist across requests.

See `docs/superpowers/specs/2026-07-29-foundation-db-screenshot-ingestion-design.md`
for the full design and the list of sub-projects planned on top of this
(outreach generation, application tracking, blind-spot analysis, job posting
surfacing).
