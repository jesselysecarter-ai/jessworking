# Alumni Networking App — Foundation + Ranking Engine + Outreach Generation

## Setup

1. `python -m venv .venv && source .venv/bin/activate`
2. `pip install -r requirements.txt`
3. `cp .env.example .env` and fill in `ANTHROPIC_API_KEY`
4. `uvicorn app.main:app --reload`
5. Open http://localhost:8000/companies

## Running tests

`python -m pytest -v`

No live Anthropic API calls are made in the test suite — extraction is mocked at the
`app.extraction._call_claude` boundary, company scoring is mocked at the
`app.scoring._call_claude_research` boundary, and outreach drafting is mocked at the
`app.outreach._call_claude` boundary.

## What's here

This is the Foundation sub-project plus the Ranking Engine and Outreach Generation
built on top of it:

- **Foundation**: SQLite schema, company management, and screenshot-based alumni
  ingestion with human review before anything commits to the database.
- **Ranking Engine**: `/resume` lets you save a plain-text resume that Claude uses
  to judge company fit. `/rankings` shows companies ranked by a weighted score
  (fit, stability/growth, brand equity); scores are researched on-demand via Claude
  web search and refreshed roughly weekly (companies with no score, or a score older
  than 7 days, are re-scored the next time `/rankings` is loaded). Weights are
  adjustable from the rankings page and persist across requests.
- **Outreach Generation**: from an alum's detail page, generate a personalized
  outreach draft with Claude, using the alum's background, the target company,
  and the saved resume as context. An optional tone note lets you steer the
  draft (e.g. "be more casual"). Every generated draft is saved and the full
  draft history for that alum is shown, newest first.

See `docs/superpowers/specs/2026-07-29-foundation-db-screenshot-ingestion-design.md`
for the full design and the list of sub-projects planned on top of this
(application tracking/follow-ups, blind-spot analysis, job posting surfacing).

## Deploying to Railway

1. Create a new Railway project from this GitHub repo (or `railway up` from
   this directory with the Railway CLI).
2. Add a persistent volume mounted at `/data`.
3. Set environment variables in Railway's dashboard: `ANTHROPIC_API_KEY`,
   `WEBHOOK_SECRET` (a random string you generate), `DB_PATH=/data/app.db`,
   `SCREENSHOT_DIR=/data/screenshots`.
4. Railway builds and runs the `Dockerfile` automatically and assigns a
   public URL (Settings → Networking → Generate Domain if not automatic).
5. Use that public URL for the Zapier webhook target:
   `https://<your-railway-domain>/webhooks/reply-detected`.

### Securing the deployment

Once this app has a public Railway URL, every route except `/health` and
`/webhooks/reply-detected` is protected by HTTP Basic Auth — but only once
you set credentials. In Railway's dashboard (not your local `.env`, since
local dev is meant to stay open for convenience), set **both**
`APP_USERNAME` and `APP_PASSWORD` to values only you know. If either is left
unset, or only one is set, requests to protected routes will be rejected
(fail closed) rather than allowed through. Your browser will prompt for
these credentials the first time you visit the app.
