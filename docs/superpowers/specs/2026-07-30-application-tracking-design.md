# Application Tracking & Follow-Up Automation — Design

## Context

This is the fourth sub-project of the personal job-networking application,
built on top of Foundation (schema + screenshot ingestion), Ranking Engine
(resume storage + weighted company ranking), and Outreach Generation
(Claude-drafted personalized emails per alum). All three are merged.

This sub-project tracks the status of the user's outreach to each alum
(sent → replied → interview) and surfaces who's due for a follow-up. It
also feeds a positive signal back into the Ranking Engine: reaching the
interview stage at a company is strong real-world evidence that company is
a good match, and should visibly bump that company's ranking.

Remaining sub-projects after this one: blind-spot summary view and job
posting surfacing.

## Goals

- Let the user mark their outreach to an alum as Sent, then (once sent)
  as Replied or Interview.
- Surface a "Follow-ups" list: every alum who was sent outreach 7+ days
  ago with no reply and no further status change.
- When the user reaches Interview status via any alum at a company, boost
  that company's ranking with a fixed bonus and show a visible badge on
  the rankings page.

## Non-goals (deferred)

- AI-judged follow-up timing. The follow-up window is a fixed 7 days,
  computed the same way Ranking Engine's staleness check works — no new
  Claude call needed for this sub-project.
- Offer/Rejected end states — the funnel stops at Interview for now.
- Any change to the Ranking Engine's user-adjustable weights (fit /
  stability-growth / brand-equity). The interview bonus is additive on
  top of the existing weighted score, not a fourth weight.
- Blind-spot analysis, job posting surfacing.
- Auto-detecting Interview status — email replies can't reliably signal
  "this became an interview," so that stage stays manual-only even with
  the Zapier integration below.

**Revision note:** an earlier draft of this spec deferred Gmail/Zapier
reply detection entirely, since the app ran locally with no public URL.
That's superseded below — the user asked for it, so this sub-project now
includes deploying the app (Railway) so it has a public URL, and a
Zapier-driven webhook for auto-detecting replies. The manual "They
Replied" button (below) stays as a backup regardless.

## Data Model

```
outreach_status
  alum_id      INTEGER PRIMARY KEY REFERENCES alumni(id)  -- one row per alum
  status       TEXT NOT NULL DEFAULT 'not_sent'
               CHECK (status IN ('not_sent', 'sent', 'replied', 'interview'))
  sent_at      TEXT           -- nullable, set when status becomes 'sent'
  replied_at   TEXT           -- nullable, set when status becomes 'replied'
  interview_at TEXT           -- nullable, set when status becomes 'interview'
  updated_at   TEXT NOT NULL
```

One row per alum (not per draft) — status belongs to the relationship
with that alum, independent of how many draft versions were generated
along the way. A row is created lazily (defaulting to `not_sent`) the
first time an alum's status is touched; an alum with no row yet is
treated as `not_sent`.

Status only moves forward (`not_sent → sent → replied → interview`); the
UI only offers the next valid transition(s) from the current status — it
does not support arbitrary jumps or moving backward, since that isn't a
real scenario the user described.

`alumni` gets one new nullable column, `email TEXT`, editable on the alum
detail page. It has no relation to LinkedIn-screenshot extraction (emails
aren't typically visible there) — the user fills it in themselves when
they're about to send outreach, since matching a future Gmail reply to an
alum depends on having their address on file.

## UI

**Alum detail page** (`/alumni/{id}`): a small status section near the
draft history showing the current status and the next available action(s)
as buttons:
- `not_sent` → "Mark as Sent"
- `sent` → "They Replied" and "Got an Interview" (either can follow "sent"
  directly, since a reply isn't required before an interview happens)
- `replied` → "Got an Interview"
- `interview` → no further action, shown as a final badge

**Follow-ups page** (`/followups`, new nav link): lists every alum with
`status = 'sent'` and `sent_at` more than 7 days ago. Computed on-demand
when the page is viewed (same pattern as Ranking Engine's staleness
check) — no background scheduler. Each row links to the alum's detail
page. If the list is empty, the page says so plainly rather than showing
nothing.

**Rankings page** (`/rankings`): for any company with at least one alum
whose `outreach_status.status = 'interview'`, add a fixed bonus (0.15) to
that company's `weighted_score` (after the existing normalized
fit/stability-growth/brand-equity computation, capped so the total never
exceeds 1.0) and show a small "🎯 Interview in progress" badge next to
that company's name.

## Routes

- `POST /alumni/{alum_id}/status` — body includes the target status
  (`sent` / `replied` / `interview`); validates it's a legal forward
  transition from the current status, updates `outreach_status` (creating
  the row if it doesn't exist), sets the corresponding timestamp, and
  redisplays the alum detail page.
- `POST /alumni/{alum_id}/email` — sets/updates the alum's `email` field,
  redisplays the alum detail page.
- `GET /followups` — the due-for-follow-up list described above.
- `POST /webhooks/reply-detected` — the Zapier-facing webhook (see below).
- `base.html` nav gets a "Follow-ups" link.

## Deployment (Railway)

This sub-project also deploys the app, since the webhook below needs a
public URL:

- `Dockerfile`: Python 3.11-slim base, installs `requirements.txt`, runs
  `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
- A Railway service built from this Dockerfile (or the repo directly, if
  Railway's Python buildpack is simpler than maintaining a Dockerfile —
  implementation's call, either satisfies "runs in a container Railway
  manages").
- A Railway volume mounted at `/data`, with `DB_PATH=/data/app.db` and
  `SCREENSHOT_DIR=/data/screenshots` set as environment variables so
  Railway's redeploys don't wipe the database or uploaded screenshots.
- `ANTHROPIC_API_KEY` and a new `WEBHOOK_SECRET` (random string the user
  generates once) set as Railway environment variables/secrets — never
  committed to the repo.
- The local `.env`-based workflow keeps working unchanged for local dev;
  Railway just supplies the same env vars a different way (its dashboard),
  which `app/main.py`'s existing `load_dotenv()` doesn't interfere with
  (it's a no-op if no `.env` file is present).

## Reply-Detection Webhook

`POST /webhooks/reply-detected`:

- Requires a header, e.g. `Authorization: Bearer <WEBHOOK_SECRET>`,
  matched against the `WEBHOOK_SECRET` environment variable. A
  missing/wrong secret returns 401 — this endpoint has no other
  authentication, so the secret is the only thing standing between it and
  the public internet.
- Accepts a JSON body with at least `from_email` (the sender's address,
  as Zapier's Gmail trigger provides it).
- Looks up an alum by exact `email` match. If found and their current
  `outreach_status.status == 'sent'`, advances them to `replied` (same
  transition function the manual button uses) and returns 200. If no
  alum matches, or the matched alum isn't currently `sent` (e.g. already
  `replied`/`interview`, or `not_sent`), it's a no-op that still returns
  200 — Zapier shouldn't see errors for "nothing to do here" cases, only
  for genuine auth failures.
- This is the one piece of the app that accepts unauthenticated-by-default
  traffic from the public internet (everything else is a local single-user
  tool), so the secret check is the load-bearing security control and
  must run before any database lookup.

**What the user configures in Zapier itself** (outside this codebase, no
code to write): a Zap with a Gmail "New Email" trigger (filtered to their
inbox, optionally scoped further) and a "Webhooks by Zapier" POST action
targeting `https://<railway-app>/webhooks/reply-detected`, with the
`Authorization` header set to the shared secret and a JSON body mapping
Gmail's sender-email field to `from_email`. Exact click-through steps are
given once the app is deployed and the real URL/secret exist.

## Error Handling

- An invalid transition request (e.g. trying to mark `not_sent` alum as
  `replied` directly, or moving backward) returns HTTP 400 rather than
  silently applying it — this is a pure data-integrity check with no
  external API call involved, so there's no "failure isolation" concern
  like the Claude-calling sub-projects have.
- No new Claude API call in this sub-project at all — status tracking and
  the follow-up list are both plain SQL/date logic, and the ranking bonus
  is a simple additive adjustment to an already-computed score.

## Testing

- Unit tests for the status transition logic: each legal transition
  succeeds and sets the right timestamp; illegal transitions (skipping a
  stage, moving backward) are rejected.
- Unit test for the follow-up list: an alum sent 8 days ago with no reply
  appears; one sent 3 days ago does not; one sent 8 days ago but already
  `replied` does not.
- Unit test for the ranking bonus: a company with an `interview`-status
  alum gets `weighted_score` boosted by exactly 0.15 (capped at 1.0);
  a company with only `sent`/`replied` alumni does not.
- Route tests: status update round-trip via `POST /alumni/{id}/status`;
  `/followups` page renders the right alums; `/rankings` shows the badge
  for a boosted company.
- Webhook tests: correct secret + matching `sent` alum advances to
  `replied`; correct secret + no matching email is a 200 no-op; correct
  secret + matched alum not in `sent` status is a 200 no-op; missing or
  wrong secret returns 401 and does not touch the database.
