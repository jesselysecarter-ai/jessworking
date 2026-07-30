# Outreach Generation — Design

## Context

This is the third sub-project of the personal job-networking application,
built on top of Foundation (SQLite schema + screenshot ingestion) and
Ranking Engine (resume storage + weighted company ranking). Both are
already merged. This sub-project adds personalized outreach email
drafting for alumni, using data already captured by the earlier
sub-projects: alum profile (name, title, connection context, education,
experience), company info (name, industry, notes), and the user's resume.

Remaining sub-projects after this one: application tracking & follow-up
automation, blind-spot summary view, and job posting surfacing.

## Goals

- Generate a personalized outreach draft for a given alum, using their
  profile, their company's info, and the user's resume.
- Let the user add an optional free-text note to steer tone/angle before
  generating (e.g. "mention I noticed they switched from consulting").
- Save every generated draft (not just the latest) so a history
  accumulates per alum; drafts are editable in the UI before the user
  copies them out to send elsewhere.
- Surface generation on the existing alum detail page — no new page.

## Non-goals (deferred to later sub-projects)

- Actually sending email (via SMTP/Gmail API or any other provider). The
  user copies the draft and sends it themselves through whatever channel
  they use (often LinkedIn, not email).
- Tracking whether a draft was sent, or whether the alum responded — that
  is the application-tracking sub-project's job. This sub-project only
  produces drafts; it does not add a "sent" status.
- Blind-spot analysis, job posting surfacing.

## Data Model

```
outreach_drafts
  id           INTEGER PRIMARY KEY
  alum_id      INTEGER NOT NULL REFERENCES alumni(id)
  tone_note    TEXT           -- nullable, the user's optional steering input
  draft_text   TEXT NOT NULL
  created_at   TEXT NOT NULL
```

No status/sent field — deliberately out of scope per the non-goals above.
Every generation inserts a new row; nothing is ever overwritten, so old
drafts remain visible in history.

## Generation

`app/outreach.py::generate_draft(conn, alum_id, tone_note=None) -> str`
makes a single Claude API call (plain text — no vision or web-search tools
needed here, unlike screenshot extraction or company research) with a
prompt built from:

- The alum's profile: `full_name`, `current_title`, `connection_context`,
  `education` entries, `experience` entries (all already available via
  `app.alumni.get_alum`).
- The alum's company: `name`, `industry`, `notes` (via
  `app.companies.get_company`).
- The user's resume: `raw_text` (via `app.resume.get_resume`; if none is
  saved, the prompt notes that and generation proceeds with company/alum
  context only — it does not block on a missing resume).
- The optional `tone_note`, if provided.

The call boundary is mockable the same way as `app.extraction._call_claude`
and `app.scoring._call_claude_research` — no live API calls in tests.

On success, the returned text is saved as a new `outreach_drafts` row
(with the `tone_note` that produced it) and returned to the caller.

## UI

The alum detail page (`/alumni/{id}`) gains a new section:

- A small form: an optional `tone_note` textarea + a "Generate Draft"
  button, posting to `POST /alumni/{alum_id}/draft-outreach`.
- Below it, the draft history for this alum, newest first, each rendered
  in an editable `<textarea>` (pre-filled with the draft text) so the user
  can tweak before copying it out manually. Each entry also shows its
  `tone_note` (if any) and `created_at`, for context on why that version
  reads the way it does.

No new page or route beyond the one POST endpoint and the alum detail
page's added section.

## Error Handling

If `generate_draft`'s Claude call fails (network error, any exception),
the route catches it broadly (matching the pattern already used for
`score_company` calls on `/rankings`), shows an inline error message on
the alum detail page, and does not save a draft row — a failed generation
leaves the draft history unchanged rather than saving a blank/broken
entry.

## Testing

- Unit test for `generate_draft`: mock the Claude call boundary, assert
  the prompt sent to it actually includes the alum's name, the company's
  name, and (when present) the resume text and tone note — a real check
  that context is being incorporated, not a trivial pass-through test.
- Unit test: `generate_draft` with no resume saved still succeeds (doesn't
  raise), using only alum/company context.
- Test that multiple generations for the same alum produce multiple
  `outreach_drafts` rows, and that fetching them returns newest-first.
- Route test: `POST /alumni/{id}/draft-outreach` with a mocked successful
  generation creates a row and redisplays it on the alum page.
- Route test: a mocked generation failure does not crash the alum detail
  page and does not create a draft row.
