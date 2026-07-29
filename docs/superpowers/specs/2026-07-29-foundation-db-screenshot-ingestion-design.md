# Foundation: Database + Screenshot Ingestion — Design

## Context

This is the first of several sub-projects building a personalized job-networking
application. The full application (specced and built incrementally, one
sub-project at a time) will eventually support:

1. **Foundation** (this spec) — SQLite schema + screenshot ingestion pipeline.
2. Resume-fit ranking engine — weighted company ranking (fit / stability &
   growth / brand equity & longevity), re-ranked periodically.
3. Personalized outreach generation — draft emails to alumni, customized to
   company and target's background.
4. Application tracking & follow-up automation — weekly self-updating status
   (alumni responses, interview progress) and AI-judged follow-up triggers.
5. Blind-spot summary view — gap analysis across all tracked applications.
6. Job posting surfacing — pull open roles at target companies.

Nothing else in the application works without the Foundation, so it's built
first. Sub-projects 2–6 will each get their own design spec and build on the
schema and ingestion pipeline defined here.

## Goals (this sub-project)

- Store alumni and target-company data locally in SQLite.
- Let the user add target companies manually, or enrich them via screenshot.
- Let the user add alumni exclusively via LinkedIn screenshot upload, with a
  human-reviewed extraction step before anything is committed to the database.
- Provide a local web UI to drive uploads, review extractions, and browse
  stored records.

## Non-goals (deferred to later sub-projects)

- Ranking/scoring companies.
- Generating outreach emails.
- Tracking application/response status or follow-up triggers.
- Blind-spot analysis.
- Job posting search.

## Architecture

- **Backend**: Python 3, FastAPI.
- **Storage**: SQLite (single local file, e.g. `./data/app.db`).
- **Frontend**: Server-rendered HTML via Jinja2 templates with minimal JS
  (drag-and-drop upload, simple forms). No SPA framework — this is a personal
  local tool, not a product with external users.
- **AI**: Anthropic Claude API (vision-capable model) for screenshot
  extraction, using the user's own API key stored in a local `.env` file
  (never committed to git).
- **Why FastAPI**: later sub-projects need scheduled background jobs (weekly
  re-ranking, follow-up-trigger evaluation), which FastAPI accommodates
  cleanly (e.g. via APScheduler or a standalone script sharing the same data
  layer). Keeping one language/framework across the whole app avoids
  integration overhead as features are added incrementally.
- **Why Claude vision over OCR+regex**: LinkedIn screenshot layouts vary
  enough (different sections visible, different zoom/crop, light/dark mode)
  that rule-based OCR parsing would be brittle. A vision-capable LLM with a
  structured-extraction prompt handles layout variation far better, and the
  app already depends on Claude for outreach generation, ranking rationale,
  and blind-spot analysis, so this isn't adding a new dependency.

## Data Model

```
companies
  id                INTEGER PRIMARY KEY
  name              TEXT NOT NULL
  status            TEXT NOT NULL  -- 'target' | 'prospect'
  industry          TEXT
  notes             TEXT
  stability_score   REAL           -- nullable; populated by ranking sub-project
  growth_score      REAL           -- nullable; populated by ranking sub-project
  brand_equity_score REAL          -- nullable; populated by ranking sub-project
  created_at        TEXT NOT NULL
  updated_at        TEXT NOT NULL

alumni
  id                  INTEGER PRIMARY KEY
  company_id          INTEGER NOT NULL REFERENCES companies(id)
  full_name           TEXT NOT NULL
  linkedin_url        TEXT           -- nullable
  current_title       TEXT
  connection_context  TEXT           -- how the user knows/found them
  created_at          TEXT NOT NULL
  updated_at          TEXT NOT NULL

alumni_education
  id           INTEGER PRIMARY KEY
  alum_id      INTEGER NOT NULL REFERENCES alumni(id)
  school       TEXT NOT NULL
  degree       TEXT
  grad_year    INTEGER

alumni_experience
  id            INTEGER PRIMARY KEY
  alum_id       INTEGER NOT NULL REFERENCES alumni(id)
  company_name  TEXT NOT NULL
  title         TEXT
  start_date    TEXT
  end_date      TEXT           -- nullable = current role

screenshots
  id                  INTEGER PRIMARY KEY
  alum_id             INTEGER REFERENCES alumni(id)     -- exactly one of
  company_id          INTEGER REFERENCES companies(id)  -- alum_id/company_id is set
  file_path           TEXT NOT NULL
  uploaded_at          TEXT NOT NULL
  raw_extracted_json   TEXT           -- full LLM extraction response, for audit/debug
  extraction_status    TEXT NOT NULL  -- 'pending' | 'parsed' | 'reviewed' | 'error'
  error_message        TEXT           -- nullable, set when status = 'error'
```

`alumni_education` and `alumni_experience` are separate tables (rather than
JSON blobs) because they're genuinely one-to-many structured data, and later
sub-projects (especially blind-spot analysis) need to query across them (e.g.
"most alumni I'm reaching have consulting backgrounds I don't").

## Ingestion Flow

1. User uploads one or more screenshots via the web UI, tagging each as
   belonging to a new/existing alum or a company. (The app may suggest a
   match by context, but the user confirms the target.)
2. Backend saves the raw image to local disk (`./data/screenshots/`) and
   calls the Claude API with a vision extraction prompt scoped to the
   relevant schema (alum fields vs. company fields).
3. Extracted fields are shown in an editable review form. **Nothing writes to
   the database until the user confirms** — LLM extraction can misread a
   field (wrong company, truncated title, merged education entries, etc.).
4. On confirm, the app upserts into `alumni` / `alumni_education` /
   `alumni_experience`, or `companies`. The `screenshots` row retains the raw
   extraction JSON for audit/debugging regardless of outcome.
5. Companies can also be created manually up front (name + status only) and
   later enriched via a company-page screenshot through the same pipeline.

## Duplicate Handling

Before inserting a new alum, the app checks for likely duplicates:

- Exact match on `linkedin_url`, or
- Fuzzy match on `full_name` + `company_id`.

Matches are flagged in the review UI for the user to either merge into the
existing record or explicitly confirm as a separate person. No automatic
merging.

## Error Handling

- Image upload failures (unsupported format, unreadable file) are rejected
  at upload time with a clear message.
- Claude API failures (network error, malformed/empty extraction) set
  `extraction_status = 'error'` and store the failure reason in
  `error_message`; the screenshot appears in the UI with a retry action
  rather than failing silently or blocking other uploads.
- Partial extractions (e.g. name found but title missing) are surfaced as-is
  in the review form for the user to fill in manually — not treated as
  errors.

## Testing

- Unit tests for extraction-JSON parsing logic, using mocked Claude API
  responses (no live API calls in the test suite).
- Schema/migration tests (tables create cleanly, constraints hold).
- Integration test covering the full upload → review → commit flow using a
  fixture image and a mocked extraction response.
- Duplicate-detection tests covering exact and fuzzy match cases.
