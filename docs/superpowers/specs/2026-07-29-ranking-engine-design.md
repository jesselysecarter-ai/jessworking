# Ranking Engine — Design

## Context

This is the second sub-project of the personal job-networking application,
built on top of the Foundation sub-project (SQLite schema + screenshot
ingestion, spec at
`docs/superpowers/specs/2026-07-29-foundation-db-screenshot-ingestion-design.md`).
Foundation already stores target companies with nullable
`stability_score`, `growth_score`, and `brand_equity_score` columns on
`companies`, anticipating this sub-project.

Remaining sub-projects after this one: personalized outreach generation,
application tracking & follow-up automation, blind-spot summary view, and
job posting surfacing. Nothing else in this spec addresses those.

## Goals

- Let the user paste and update their resume as plain text.
- Automatically research each target company (via Claude with web search)
  to produce a fit score (resume vs. company), a stability/growth score,
  and a brand-equity/longevity score, each with a short rationale.
- Compute a weighted overall ranking across all target companies, with
  user-adjustable weights across the three factors.
- Refresh stale scores (>7 days old) automatically when the ranked list is
  viewed — no background scheduler required for this sub-project.

## Non-goals (deferred to later sub-projects)

- Outreach email generation.
- Application/response tracking or follow-up triggers.
- Blind-spot analysis (though rationale text stored here will feed it later).
- Job posting search.
- A true background scheduler (weekly automatic re-ranking without the user
  opening the app) — deferred; on-demand refresh is sufficient for now.

## Data Model

### `resume` (new table)

```
resume
  id          INTEGER PRIMARY KEY  -- always 1, single-row table
  raw_text    TEXT NOT NULL
  updated_at  TEXT NOT NULL
```

Single row, upserted on save. There is only ever one "current resume" — no
versioning in this sub-project.

### `companies` (migration — new nullable columns)

Foundation's `companies` table already has `stability_score`,
`growth_score`, `brand_equity_score` (all nullable REAL). This sub-project
adds, via an `ALTER TABLE` migration run at startup (guarded by a
`PRAGMA table_info` check so it's safe to run against an existing DB):

```
fit_score              REAL     -- nullable, resume-vs-company match, 0-1
fit_rationale           TEXT     -- nullable, one-line explanation
stability_rationale     TEXT     -- nullable
growth_rationale        TEXT     -- nullable
brand_equity_rationale  TEXT     -- nullable
scores_updated_at       TEXT     -- nullable, ISO timestamp of last research pass
```

Rationale columns exist so the user can see *why* a company was scored a
given way, and so the later blind-spot-analysis sub-project has rationale
text to mine without re-researching.

### `ranking_weights` (new table)

```
ranking_weights
  id                      INTEGER PRIMARY KEY  -- always 1, single-row table
  weight_fit              REAL NOT NULL DEFAULT 0.3333
  weight_stability_growth REAL NOT NULL DEFAULT 0.3333
  weight_brand_equity     REAL NOT NULL DEFAULT 0.3334
```

Single row, defaults to equal thirds. Weights are normalized (divided by
their sum) at ranking-computation time, so they don't strictly need to sum
to 1 in storage.

## Scoring

One function, `score_company(conn, company_id)`, makes a single Claude API
call per company (not four), with the web-search tool enabled, passing:

- The company's `name`, `industry`, `notes`.
- The current resume's `raw_text` (if any — if no resume is saved yet,
  `fit_score`/`fit_rationale` are left null and a note is shown in the UI
  prompting the user to add a resume).

The call returns a single JSON object with `fit_score`, `fit_rationale`,
`stability_score`, `stability_rationale`, `growth_score`,
`growth_rationale`, `brand_equity_score`, `brand_equity_rationale` (scores
0-1, rationale one sentence each). The result is written back to the
company's row along with `scores_updated_at = now()`.

Making one combined call (rather than separate calls per factor) limits
API cost and keeps the rationale internally consistent — e.g. the model
reasons about the company once, not four times independently.

## Ranking Computation

`GET /rankings`:

1. For every company whose `scores_updated_at` is null or more than 7 days
   old, call `score_company`. A failure for one company (API error,
   malformed response) is caught, leaves that company's prior scores (or
   nulls, if never scored) in place, and is flagged inline on the page —
   it does not block the rest of the list from rendering.
2. Load the current weights from `ranking_weights`.
3. For each company with at least one non-null score component, compute:

   ```
   normalized_weights = weights / sum(weights)
   stability_growth = average of non-null {stability_score, growth_score}
   weighted_score = w_fit * (fit_score or 0)
                   + w_stability_growth * (stability_growth or 0)
                   + w_brand * (brand_equity_score or 0)
   ```

   Companies with no scores at all yet (never successfully researched)
   sort to the bottom, shown with a "not yet scored" label instead of a
   number.
4. Render companies sorted descending by `weighted_score`, each showing its
   three component scores + rationales and the overall weighted number.
5. A form at the top of the page shows the three current weights (as
   editable number inputs); submitting `POST /rankings/weights` updates
   `ranking_weights` and redirects back to `/rankings`, which re-sorts
   using cached scores — no new research calls triggered by a weight change
   alone.

## Routes

- `GET /resume` — form showing current resume text (empty if none saved).
- `POST /resume` — upserts the single resume row, redirects to `/resume`.
- `GET /rankings` — refreshes stale scores, renders the ranked list + weight
  form.
- `POST /rankings/weights` — updates weights, redirects to `/rankings`.
- `base.html` nav gets two new links: "Resume" and "Rankings".

## Error Handling

- `score_company` failures (network error, malformed JSON, web-search
  tool error) are caught per-company; the company keeps its last-known
  scores (or "not yet scored") and an inline error note, rather than
  raising and breaking the whole `/rankings` page.
- No resume saved yet: `/rankings` still renders using stability/growth/
  brand-equity only (fit contributes 0), with a banner prompting the user
  to add a resume for fit scoring to activate.

## Testing

- Unit tests for the weighted-score math: given known component scores and
  weights (including missing components), assert the computed score and
  resulting sort order.
- Unit test for the staleness check: a company scored >7 days ago is
  selected for rescoring; one scored within 7 days is not.
- `score_company` tests mock the Claude call boundary the same way
  Foundation's `extraction.py` does — no live API or web-search calls in
  the test suite.
- Route test verifying a failed `score_company` call for one company does
  not prevent `/rankings` from rendering the rest of the list.
- Route tests for resume save/load and weight update round-trips.
