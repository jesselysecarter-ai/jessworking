# Outreach Generation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Claude-generated, personalized outreach email drafts per alum, with an optional tone-steering note, saved history, and editable-before-copy display on the existing alum detail page.

**Architecture:** Extends the existing Foundation + Ranking Engine app. One new table (`outreach_drafts`), one new module (`app/outreach.py`) with a mockable Claude call boundary matching the established pattern (`app.extraction._call_claude`, `app.scoring._call_claude_research`), and additions to the existing alum detail route/template.

**Tech Stack:** Same as prior sub-projects — Python 3.11, FastAPI, stdlib `sqlite3`, Jinja2, `anthropic` SDK, pytest, httpx.

## Global Constraints

- No live Anthropic API calls in the test suite — mock `outreach._call_claude`, same pattern as the two existing boundaries.
- A failed draft generation must not crash the alum detail page or create a broken/empty draft row — render the existing page with an inline error instead.
- Use `str | None` union syntax (Python 3.10+); the project runs on a Python 3.11 venv at `.venv/`.
- Run tests via `source .venv/bin/activate && python -m pytest -v`.
- `outreach_drafts` is a brand-new table (not an ALTER on an existing one) — add it to `app/schema.sql` only; no `run_migrations` change is needed since `init_db`'s `CREATE TABLE IF NOT EXISTS` picks it up on every startup, including against an existing database.

---

## File Structure

```
app/
  schema.sql        # MODIFY: add outreach_drafts table
  outreach.py        # NEW: generate_draft, create_draft, list_drafts_for_alum, _call_claude
  main.py             # MODIFY: extend alum detail route, add POST /alumni/{id}/draft-outreach
templates/
  alum_detail.html     # MODIFY: add draft form + draft history + error display
tests/
  test_outreach.py       # NEW
  test_routes_outreach.py # NEW
```

---

### Task 1: `outreach_drafts` table + `app/outreach.py`

**Files:**
- Modify: `app/schema.sql`
- Create: `app/outreach.py`
- Test: `tests/test_outreach.py`

**Interfaces:**
- Consumes: `app.db.get_connection`, `app.db.init_db`, `app.alumni.get_alum`, `app.companies.get_company`, `app.resume.get_resume`, `app.companies.create_company`, `app.alumni.create_alum`, `app.alumni.add_education`, `app.alumni.add_experience`, `app.resume.save_resume`
- Produces:
  - `_call_claude(prompt: str) -> str` — internal boundary, mockable in tests.
  - `create_draft(conn, alum_id: int, tone_note: str | None, draft_text: str) -> int`
  - `list_drafts_for_alum(conn, alum_id: int) -> list[dict]` — newest first (highest id first)
  - `generate_draft(conn, alum_id: int, tone_note: str | None = None) -> str` — builds the prompt, calls `_call_claude`, saves the result via `create_draft`, returns the draft text. Raises whatever `_call_claude` raises (no wrapping exception type — the caller is expected to catch broadly, per the Global Constraints).

- [ ] **Step 1: Add `outreach_drafts` to `app/schema.sql`** (append to the existing file, after the `ranking_weights` table / default-row insert added by the Ranking Engine sub-project)

```sql
CREATE TABLE IF NOT EXISTS outreach_drafts (
    id INTEGER PRIMARY KEY,
    alum_id INTEGER NOT NULL REFERENCES alumni(id),
    tone_note TEXT,
    draft_text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
```

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_outreach.py
import pytest
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app.alumni import create_alum, add_education, add_experience
from app.resume import save_resume
from app import outreach


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


@pytest.fixture
def alum_id(conn):
    company_id = create_company(conn, "Acme Corp", "target", industry="Software")
    alum_id = create_alum(
        conn, company_id, "Jane Doe",
        current_title="Senior Engineer", connection_context="Met at alumni mixer",
    )
    add_education(conn, alum_id, "State University", degree="BS CS", grad_year=2015)
    add_experience(conn, alum_id, "Prior Co", title="Junior Engineer")
    return alum_id


def test_create_and_list_drafts_newest_first(conn, alum_id):
    create_draft_id_1 = outreach.create_draft(conn, alum_id, None, "First draft text")
    create_draft_id_2 = outreach.create_draft(conn, alum_id, "be more casual", "Second draft text")

    drafts = outreach.list_drafts_for_alum(conn, alum_id)

    assert len(drafts) == 2
    assert drafts[0]["draft_text"] == "Second draft text"
    assert drafts[0]["tone_note"] == "be more casual"
    assert drafts[1]["draft_text"] == "First draft text"


def test_generate_draft_saves_and_returns_text(conn, alum_id, monkeypatch):
    monkeypatch.setattr(outreach, "_call_claude", lambda prompt: "Generated outreach message.")

    result = outreach.generate_draft(conn, alum_id)

    assert result == "Generated outreach message."
    drafts = outreach.list_drafts_for_alum(conn, alum_id)
    assert len(drafts) == 1
    assert drafts[0]["draft_text"] == "Generated outreach message."


def test_generate_draft_prompt_includes_alum_and_company_context(conn, alum_id, monkeypatch):
    captured = {}

    def fake_call(prompt):
        captured["prompt"] = prompt
        return "some draft"

    monkeypatch.setattr(outreach, "_call_claude", fake_call)
    outreach.generate_draft(conn, alum_id)

    assert "Jane Doe" in captured["prompt"]
    assert "Acme Corp" in captured["prompt"]
    assert "Senior Engineer" in captured["prompt"]


def test_generate_draft_includes_resume_when_present(conn, alum_id, monkeypatch):
    save_resume(conn, "10 years of Python experience")
    captured = {}

    def fake_call(prompt):
        captured["prompt"] = prompt
        return "some draft"

    monkeypatch.setattr(outreach, "_call_claude", fake_call)
    outreach.generate_draft(conn, alum_id)

    assert "10 years of Python experience" in captured["prompt"]


def test_generate_draft_works_without_resume(conn, alum_id, monkeypatch):
    monkeypatch.setattr(outreach, "_call_claude", lambda prompt: "some draft")
    result = outreach.generate_draft(conn, alum_id)  # must not raise
    assert result == "some draft"


def test_generate_draft_includes_tone_note_when_provided(conn, alum_id, monkeypatch):
    captured = {}

    def fake_call(prompt):
        captured["prompt"] = prompt
        return "some draft"

    monkeypatch.setattr(outreach, "_call_claude", fake_call)
    outreach.generate_draft(conn, alum_id, tone_note="mention their career switch")

    assert "mention their career switch" in captured["prompt"]


def test_generate_draft_propagates_call_failure(conn, alum_id, monkeypatch):
    def failing_call(prompt):
        raise RuntimeError("simulated API failure")

    monkeypatch.setattr(outreach, "_call_claude", failing_call)

    with pytest.raises(RuntimeError):
        outreach.generate_draft(conn, alum_id)

    # no draft row should have been created on failure
    assert outreach.list_drafts_for_alum(conn, alum_id) == []
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_outreach.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.outreach'`

- [ ] **Step 4: Write `app/outreach.py`**

```python
import os
from datetime import datetime, timezone

import anthropic

from app.alumni import get_alum
from app.companies import get_company
from app.resume import get_resume

MODEL = "claude-sonnet-5"

PROMPT_TEMPLATE = """You are drafting a personalized outreach message from a job seeker to an alum working at a target company.

Alum:
Name: {alum_name}
Title: {alum_title}
Connection: {connection_context}
Education: {education}
Experience: {experience}

Company: {company_name} (industry: {company_industry}; notes: {company_notes})

{resume_section}

{tone_section}

Write a warm, concise, professional outreach message (3-5 sentences) the job seeker could send this alum. Reference specific, genuine details from their background. Do not use generic flattery. Return ONLY the message text, no subject line, no commentary."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _call_claude(prompt: str) -> str:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    message = client.messages.create(
        model=MODEL,
        max_tokens=512,
        messages=[{"role": "user", "content": prompt}],
    )
    return message.content[0].text


def create_draft(conn, alum_id: int, tone_note: str | None, draft_text: str) -> int:
    cur = conn.execute(
        "INSERT INTO outreach_drafts (alum_id, tone_note, draft_text, created_at) VALUES (?, ?, ?, ?)",
        (alum_id, tone_note, draft_text, _now()),
    )
    conn.commit()
    return cur.lastrowid


def list_drafts_for_alum(conn, alum_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM outreach_drafts WHERE alum_id = ? ORDER BY id DESC", (alum_id,)
    ).fetchall()
    return [dict(row) for row in rows]


def _format_entries(items: list[dict], primary_key: str, secondary_key: str) -> str:
    if not items:
        return "none listed"
    return "; ".join(f"{i.get(primary_key, '')} ({i.get(secondary_key, '')})" for i in items)


def generate_draft(conn, alum_id: int, tone_note: str | None = None) -> str:
    alum = get_alum(conn, alum_id)
    company = get_company(conn, alum["company_id"])
    resume = get_resume(conn)

    education = _format_entries(alum["education"], "school", "degree")
    experience = _format_entries(alum["experience"], "company_name", "title")
    resume_section = (
        f"The job seeker's resume:\n{resume['raw_text']}"
        if resume
        else "No resume was provided — write generically about the job seeker's interest."
    )
    tone_section = f"Additional guidance from the job seeker: {tone_note}" if tone_note else ""

    prompt = PROMPT_TEMPLATE.format(
        alum_name=alum["full_name"],
        alum_title=alum["current_title"] or "unknown title",
        connection_context=alum["connection_context"] or "none noted",
        education=education,
        experience=experience,
        company_name=company["name"],
        company_industry=company["industry"] or "unknown",
        company_notes=company["notes"] or "none",
        resume_section=resume_section,
        tone_section=tone_section,
    )

    draft_text = _call_claude(prompt)
    create_draft(conn, alum_id, tone_note, draft_text)
    return draft_text
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_outreach.py -v`
Expected: PASS

- [ ] **Step 6: Run the full existing suite to confirm no regression**

Run: `source .venv/bin/activate && python -m pytest -v`
Expected: All 69 prior tests still PASS, plus the new ones.

- [ ] **Step 7: Commit**

```bash
git add app/schema.sql app/outreach.py tests/test_outreach.py
git commit -m "feat: add outreach draft generation and storage"
```

---

### Task 2: Draft outreach route + alum detail page updates

**Files:**
- Modify: `app/main.py`
- Modify: `templates/alum_detail.html`
- Test: `tests/test_routes_outreach.py`

**Interfaces:**
- Consumes: `app.outreach.generate_draft`, `app.outreach.list_drafts_for_alum`
- Produces: route `POST /alumni/{alum_id}/draft-outreach`; extends the existing `GET /alumni/{alum_id}` route to also pass `drafts` (and `draft_error` when applicable) to the template.

- [ ] **Step 1: Read the current `app/main.py` and `templates/alum_detail.html` in full** before editing, to see the exact existing `alum_detail_route` function and template structure (both were last modified by the Foundation and Ranking Engine sub-projects and are not reproduced here verbatim).

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_routes_outreach.py
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app.alumni import create_alum
from app import outreach


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


@pytest.fixture
def alum_id(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    return create_alum(conn, company_id, "Jane Doe", current_title="Senior Engineer")


@pytest.fixture
def client(conn, monkeypatch):
    def _guard(prompt):
        raise RuntimeError("live Claude call attempted in test — no test should reach this without its own monkeypatch")

    monkeypatch.setattr(outreach, "_call_claude", _guard)

    def override_get_db():
        yield conn

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_alum_detail_shows_empty_draft_history(client, alum_id):
    response = client.get(f"/alumni/{alum_id}")
    assert response.status_code == 200


def test_draft_outreach_creates_draft_and_redirects(client, conn, alum_id, monkeypatch):
    monkeypatch.setattr(outreach, "_call_claude", lambda prompt: "Generated draft text.")

    response = client.post(f"/alumni/{alum_id}/draft-outreach", data={"tone_note": ""}, follow_redirects=False)
    assert response.status_code == 303

    page = client.get(f"/alumni/{alum_id}")
    assert "Generated draft text." in page.text


def test_draft_outreach_with_tone_note(client, conn, alum_id, monkeypatch):
    captured = {}

    def fake_call(prompt):
        captured["prompt"] = prompt
        return "Casual draft text."

    monkeypatch.setattr(outreach, "_call_claude", fake_call)

    client.post(f"/alumni/{alum_id}/draft-outreach", data={"tone_note": "be casual"})

    assert "be casual" in captured["prompt"]
    page = client.get(f"/alumni/{alum_id}")
    assert "Casual draft text." in page.text


def test_draft_outreach_failure_does_not_crash_page_or_save_draft(client, conn, alum_id, monkeypatch):
    def failing_call(prompt):
        raise RuntimeError("simulated API failure")

    monkeypatch.setattr(outreach, "_call_claude", failing_call)

    response = client.post(f"/alumni/{alum_id}/draft-outreach", data={"tone_note": ""})

    assert response.status_code == 200
    assert "simulated API failure" in response.text
    assert outreach.list_drafts_for_alum(conn, alum_id) == []


def test_draft_outreach_multiple_drafts_shown_newest_first(client, conn, alum_id, monkeypatch):
    monkeypatch.setattr(outreach, "_call_claude", lambda prompt: "First draft.")
    client.post(f"/alumni/{alum_id}/draft-outreach", data={"tone_note": ""})

    monkeypatch.setattr(outreach, "_call_claude", lambda prompt: "Second draft.")
    client.post(f"/alumni/{alum_id}/draft-outreach", data={"tone_note": ""})

    page = client.get(f"/alumni/{alum_id}")
    assert page.text.index("Second draft.") < page.text.index("First draft.")
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_routes_outreach.py -v`
Expected: FAIL (route doesn't exist yet; `drafts`/`draft_error` not in template context)

- [ ] **Step 4: Update `app/main.py`**

Add `from app import outreach as outreach_module` to the existing block of `from app import ...` imports near the top.

Find the existing `alum_detail_route` function (added in the Foundation sub-project, signature `def alum_detail_route(alum_id: int, request: Request, conn: sqlite3.Connection = Depends(get_db)):`). Replace it and add the new POST route as follows — extract a shared render helper so both the GET route and the POST failure path use identical logic:

```python
def _render_alum_detail(
    request: Request,
    conn: sqlite3.Connection,
    alum_id: int,
    draft_error: str | None = None,
):
    alum = alumni_module.get_alum(conn, alum_id)
    if not alum:
        raise HTTPException(status_code=404)
    drafts = outreach_module.list_drafts_for_alum(conn, alum_id)
    return templates.TemplateResponse(
        "alum_detail.html",
        {"request": request, "alum": alum, "drafts": drafts, "draft_error": draft_error},
    )


@app.get("/alumni/{alum_id}")
def alum_detail_route(alum_id: int, request: Request, conn: sqlite3.Connection = Depends(get_db)):
    return _render_alum_detail(request, conn, alum_id)


@app.post("/alumni/{alum_id}/draft-outreach")
def draft_outreach_route(
    alum_id: int,
    request: Request,
    tone_note: str = Form(None),
    conn: sqlite3.Connection = Depends(get_db),
):
    try:
        outreach_module.generate_draft(conn, alum_id, tone_note=tone_note or None)
    except Exception as e:
        return _render_alum_detail(request, conn, alum_id, draft_error=str(e))
    return RedirectResponse(url=f"/alumni/{alum_id}", status_code=303)
```

Do not create a second/duplicate `alum_detail_route` — this replaces the existing one in place (same route path, same decorator, extended behavior).

- [ ] **Step 5: Update `templates/alum_detail.html`**

Append this section to the existing template, inside the `{% block content %}` (after the existing education/experience lists — read the current file to find the right insertion point):

```html
<h2>Outreach Drafts</h2>
{% if draft_error %}
<p class="error">Failed to generate draft: {{ draft_error }}</p>
{% endif %}
<form method="post" action="/alumni/{{ alum.id }}/draft-outreach">
    <textarea name="tone_note" rows="2" cols="60" placeholder="Optional: steer the tone or angle"></textarea>
    <br>
    <button type="submit">Generate Draft</button>
</form>
<ul>
    {% for draft in drafts %}
    <li>
        <em>{{ draft.created_at }}{% if draft.tone_note %} — note: {{ draft.tone_note }}{% endif %}</em>
        <br>
        <textarea rows="6" cols="60">{{ draft.draft_text }}</textarea>
    </li>
    {% endfor %}
</ul>
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_routes_outreach.py -v`
Expected: PASS

- [ ] **Step 7: Run the full suite**

Run: `source .venv/bin/activate && python -m pytest -v`
Expected: All tests PASS (prior 69 + Task 1's + Task 2's).

- [ ] **Step 8: Commit**

```bash
git add app/main.py templates/alum_detail.html tests/test_routes_outreach.py
git commit -m "feat: add draft outreach route and alum detail page updates"
```

---

## Post-plan note

This plan covers the Outreach Generation sub-project only. Application
tracking & follow-up automation, blind-spot analysis, and job posting
surfacing remain separate sub-projects, each requiring its own
brainstorming → spec → plan cycle before implementation, per
`docs/superpowers/specs/2026-07-30-outreach-generation-design.md`.
