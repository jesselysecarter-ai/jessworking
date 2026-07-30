# Application Tracking & Follow-Up Automation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Track outreach status per alum (sent → replied → interview) with manual buttons and a Zapier-driven webhook for auto-detecting replies, surface a 7-day follow-up list, bump a company's ranking when the user reaches Interview status there, and deploy the app to Railway so the webhook has a public URL to receive.

**Architecture:** Extends the existing Foundation + Ranking Engine + Outreach Generation app. One new table (`outreach_status`), one new nullable column (`alumni.email`), one new module (`app/status.py`), route additions in `app/main.py`, a ranking-computation change in `app/ranking.py`, and a `Dockerfile` + Railway deployment for the final task.

**Tech Stack:** Same as prior sub-projects — Python 3.11, FastAPI, stdlib `sqlite3`, Jinja2, pytest, httpx — plus Docker for the deployment task. No new Claude API usage in this sub-project.

## Global Constraints

- Status only moves forward: `not_sent → sent → replied → interview`. No backward transitions, no skipping stages except that both `replied` and `interview` are legal next steps from `sent` (a reply isn't required before an interview happens).
- The webhook (`POST /webhooks/reply-detected`) is the only endpoint in this app that must handle unauthenticated public traffic — it MUST reject requests without a correct `Authorization: Bearer <WEBHOOK_SECRET>` header with a 401, checked before any database access.
- Use `str | None` union syntax (Python 3.10+); the project runs on a Python 3.11 venv at `.venv/`.
- Run tests via `source .venv/bin/activate && python -m pytest -v`.
- The interview ranking bonus (0.15) only applies on top of an already-computed `weighted_score` (i.e., a company with no scores at all stays `None`/"not yet scored" regardless of interview status).

---

## File Structure

```
app/
  schema.sql        # MODIFY: add outreach_status table
  db.py              # MODIFY: add alumni.email migration column
  alumni.py           # MODIFY: add update_email, find_alum_by_email
  status.py            # NEW: transition logic, get_status, list_followups, list_company_ids_with_interview_status
  ranking.py            # MODIFY: apply interview bonus in get_ranked_companies
  main.py                # MODIFY: status routes, email route, /followups route, webhook route
templates/
  alum_detail.html         # MODIFY: status buttons + email field
  followups.html            # NEW
  rankings.html               # MODIFY: interview badge
  base.html                     # MODIFY: nav link
tests/
  test_status.py                 # NEW
  test_routes_status.py           # NEW
  test_routes_followups.py         # NEW
  test_ranking_interview_bonus.py   # NEW
  test_webhook_reply_detected.py     # NEW
Dockerfile                            # NEW
.dockerignore                          # NEW
```

---

### Task 1: `outreach_status` table, `alumni.email` column, `app/status.py`

**Files:**
- Modify: `app/schema.sql`
- Modify: `app/db.py`
- Modify: `app/alumni.py`
- Create: `app/status.py`
- Test: `tests/test_status.py`

**Interfaces:**
- Consumes: `app.db.get_connection`, `app.db.init_db`, `app.db.run_migrations`, `app.companies.create_company`, `app.alumni.create_alum`
- Produces:
  - `app.alumni.update_email(conn, alum_id: int, email: str | None) -> None`
  - `app.alumni.find_alum_by_email(conn, email: str) -> dict | None`
  - `app.status.VALID_TRANSITIONS: dict[str, set[str]]`
  - `app.status.FOLLOWUP_THRESHOLD_DAYS: int = 7`
  - `app.status.get_status(conn, alum_id: int) -> dict` — always returns a dict (synthesizes `{"alum_id": alum_id, "status": "not_sent", "sent_at": None, "replied_at": None, "interview_at": None, "updated_at": None}` if no row exists)
  - `app.status.update_status(conn, alum_id: int, new_status: str) -> dict` — raises `ValueError` on an illegal transition; returns the updated status dict on success
  - `app.status.list_followups(conn) -> list[dict]` — alum + status fields for every alum with `status='sent'` and `sent_at` older than `FOLLOWUP_THRESHOLD_DAYS` days, oldest first
  - `app.status.list_company_ids_with_interview_status(conn) -> set[int]`

- [ ] **Step 1: Add `outreach_status` to `app/schema.sql`** (append after `outreach_drafts`)

```sql
CREATE TABLE IF NOT EXISTS outreach_status (
    alum_id INTEGER PRIMARY KEY REFERENCES alumni(id),
    status TEXT NOT NULL DEFAULT 'not_sent' CHECK (status IN ('not_sent', 'sent', 'replied', 'interview')),
    sent_at TEXT,
    replied_at TEXT,
    interview_at TEXT,
    updated_at TEXT NOT NULL
);
```

- [ ] **Step 2: Add `alumni.email` migration to `app/db.py`**

Find the existing `_COMPANY_SCORE_COLUMNS` dict and `run_migrations` function (added by the Ranking Engine sub-project). Add a parallel dict and extend `run_migrations`:

```python
_ALUMNI_COLUMNS = {
    "email": "TEXT",
}
```

In `run_migrations`, after the existing `companies` column loop, add:

```python
    existing_alumni = {row["name"] for row in conn.execute("PRAGMA table_info(alumni)")}
    for column, sql_type in _ALUMNI_COLUMNS.items():
        if column not in existing_alumni:
            conn.execute(f"ALTER TABLE alumni ADD COLUMN {column} {sql_type}")
    conn.commit()
```

- [ ] **Step 3: Write the failing tests**

```python
# tests/test_status.py
from datetime import datetime, timedelta, timezone
import pytest
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app.alumni import create_alum, update_email, find_alum_by_email
from app import status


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
    return create_alum(conn, company_id, "Jane Doe")


def test_update_and_find_alum_by_email(conn, alum_id):
    update_email(conn, alum_id, "jane@example.com")
    found = find_alum_by_email(conn, "jane@example.com")
    assert found["id"] == alum_id


def test_find_alum_by_email_no_match_returns_none(conn):
    assert find_alum_by_email(conn, "nobody@example.com") is None


def test_get_status_defaults_to_not_sent(conn, alum_id):
    result = status.get_status(conn, alum_id)
    assert result["status"] == "not_sent"
    assert result["sent_at"] is None


def test_update_status_not_sent_to_sent(conn, alum_id):
    result = status.update_status(conn, alum_id, "sent")
    assert result["status"] == "sent"
    assert result["sent_at"] is not None


def test_update_status_sent_to_replied(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    result = status.update_status(conn, alum_id, "replied")
    assert result["status"] == "replied"
    assert result["replied_at"] is not None


def test_update_status_sent_to_interview_directly(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    result = status.update_status(conn, alum_id, "interview")
    assert result["status"] == "interview"


def test_update_status_replied_to_interview(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "replied")
    result = status.update_status(conn, alum_id, "interview")
    assert result["status"] == "interview"


def test_update_status_rejects_skipping_from_not_sent_to_replied(conn, alum_id):
    with pytest.raises(ValueError):
        status.update_status(conn, alum_id, "replied")


def test_update_status_rejects_backward_transition(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "replied")
    with pytest.raises(ValueError):
        status.update_status(conn, alum_id, "sent")


def test_update_status_rejects_transition_from_interview(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "interview")
    with pytest.raises(ValueError):
        status.update_status(conn, alum_id, "replied")


def test_list_followups_includes_stale_sent(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    conn.execute("UPDATE outreach_status SET sent_at = ? WHERE alum_id = ?", (old, alum_id))
    conn.commit()

    followups = status.list_followups(conn)
    assert len(followups) == 1
    assert followups[0]["alum_id"] == alum_id


def test_list_followups_excludes_recent_sent(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    recent = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    conn.execute("UPDATE outreach_status SET sent_at = ? WHERE alum_id = ?", (recent, alum_id))
    conn.commit()

    assert status.list_followups(conn) == []


def test_list_followups_excludes_already_replied(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "replied")
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    conn.execute("UPDATE outreach_status SET sent_at = ? WHERE alum_id = ?", (old, alum_id))
    conn.commit()

    assert status.list_followups(conn) == []


def test_list_company_ids_with_interview_status(conn):
    company_a = create_company(conn, "InterviewCo", "target")
    company_b = create_company(conn, "NoInterviewCo", "target")
    alum_a = create_alum(conn, company_a, "Alum A")
    alum_b = create_alum(conn, company_b, "Alum B")
    status.update_status(conn, alum_a, "sent")
    status.update_status(conn, alum_a, "interview")
    status.update_status(conn, alum_b, "sent")

    result = status.list_company_ids_with_interview_status(conn)
    assert result == {company_a}
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_status.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.status'` (and `ImportError` for `update_email`/`find_alum_by_email`)

- [ ] **Step 5: Add `update_email` and `find_alum_by_email` to `app/alumni.py`**

Append to the existing file:

```python
def update_email(conn: sqlite3.Connection, alum_id: int, email: str | None) -> None:
    conn.execute(
        "UPDATE alumni SET email = ?, updated_at = ? WHERE id = ?",
        (email, _now(), alum_id),
    )
    conn.commit()


def find_alum_by_email(conn: sqlite3.Connection, email: str) -> dict | None:
    row = conn.execute("SELECT * FROM alumni WHERE email = ?", (email,)).fetchone()
    return dict(row) if row else None
```

- [ ] **Step 6: Write `app/status.py`**

```python
import sqlite3
from datetime import datetime, timedelta, timezone

FOLLOWUP_THRESHOLD_DAYS = 7

VALID_TRANSITIONS: dict[str, set[str]] = {
    "not_sent": {"sent"},
    "sent": {"replied", "interview"},
    "replied": {"interview"},
    "interview": set(),
}

_TIMESTAMP_COLUMN = {
    "sent": "sent_at",
    "replied": "replied_at",
    "interview": "interview_at",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_status(conn: sqlite3.Connection, alum_id: int) -> dict:
    row = conn.execute(
        "SELECT * FROM outreach_status WHERE alum_id = ?", (alum_id,)
    ).fetchone()
    if row:
        return dict(row)
    return {
        "alum_id": alum_id,
        "status": "not_sent",
        "sent_at": None,
        "replied_at": None,
        "interview_at": None,
        "updated_at": None,
    }


def update_status(conn: sqlite3.Connection, alum_id: int, new_status: str) -> dict:
    current = get_status(conn, alum_id)
    if new_status not in VALID_TRANSITIONS.get(current["status"], set()):
        raise ValueError(
            f"Cannot transition alum {alum_id} from {current['status']!r} to {new_status!r}"
        )

    now = _now()
    timestamp_column = _TIMESTAMP_COLUMN[new_status]
    conn.execute(
        f"""
        INSERT INTO outreach_status (alum_id, status, {timestamp_column}, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(alum_id) DO UPDATE SET
            status = excluded.status,
            {timestamp_column} = excluded.{timestamp_column},
            updated_at = excluded.updated_at
        """,
        (alum_id, new_status, now, now),
    )
    conn.commit()
    return get_status(conn, alum_id)


def list_followups(conn: sqlite3.Connection) -> list[dict]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=FOLLOWUP_THRESHOLD_DAYS)).isoformat()
    rows = conn.execute(
        """
        SELECT alumni.*, outreach_status.sent_at AS status_sent_at, outreach_status.status AS outreach_status
        FROM outreach_status
        JOIN alumni ON alumni.id = outreach_status.alum_id
        WHERE outreach_status.status = 'sent' AND outreach_status.sent_at < ?
        ORDER BY outreach_status.sent_at ASC
        """,
        (cutoff,),
    ).fetchall()
    return [dict(row) for row in rows]


def list_company_ids_with_interview_status(conn: sqlite3.Connection) -> set[int]:
    rows = conn.execute(
        """
        SELECT DISTINCT alumni.company_id
        FROM outreach_status
        JOIN alumni ON alumni.id = outreach_status.alum_id
        WHERE outreach_status.status = 'interview'
        """
    ).fetchall()
    return {row["company_id"] for row in rows}
```

Note: `list_followups`'s row includes both `alumni.id` (the alum's own primary key, e.g. accessible as `row["id"]` in the dict) and the alum's `id` is what templates should use to link to `/alumni/{id}` — do not use `alum_id` from `outreach_status` for the link since the `SELECT alumni.*` already brings back `id` as the alum's id column.

- [ ] **Step 7: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_status.py -v`
Expected: PASS

- [ ] **Step 8: Run the full existing suite to confirm no regression**

Run: `source .venv/bin/activate && python -m pytest -v`
Expected: All 83 prior tests still PASS, plus the new ones.

- [ ] **Step 9: Commit**

```bash
git add app/schema.sql app/db.py app/alumni.py app/status.py tests/test_status.py
git commit -m "feat: add outreach status tracking and alum email lookup"
```

---

### Task 2: Status buttons + email field on alum detail page

**Files:**
- Modify: `app/main.py`
- Modify: `templates/alum_detail.html`
- Test: `tests/test_routes_status.py`

**Interfaces:**
- Consumes: `app.status.get_status`, `app.status.update_status`, `app.alumni.update_email`
- Produces: routes `POST /alumni/{alum_id}/status`, `POST /alumni/{alum_id}/email`; extends `_render_alum_detail` (added by the Outreach Generation sub-project) to also pass `outreach_status` to the template.

- [ ] **Step 1: Read the current `app/main.py` and `templates/alum_detail.html` in full** before editing — both already have a `_render_alum_detail` helper and a draft-outreach section from the Outreach Generation sub-project; this task extends both, not replaces them.

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_routes_status.py
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app.alumni import create_alum
from app import status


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
    return create_alum(conn, company_id, "Jane Doe")


@pytest.fixture
def client(conn):
    def override_get_db():
        yield conn

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_alum_detail_shows_not_sent_by_default(client, alum_id):
    response = client.get(f"/alumni/{alum_id}")
    assert response.status_code == 200
    assert "Mark as Sent" in response.text


def test_mark_as_sent_updates_status_and_redisplays(client, conn, alum_id):
    response = client.post(f"/alumni/{alum_id}/status", data={"new_status": "sent"}, follow_redirects=False)
    assert response.status_code == 303

    page = client.get(f"/alumni/{alum_id}")
    assert "They Replied" in page.text
    assert "Got an Interview" in page.text


def test_invalid_transition_returns_400(client, conn, alum_id):
    response = client.post(f"/alumni/{alum_id}/status", data={"new_status": "replied"})
    assert response.status_code == 400
    assert status.get_status(conn, alum_id)["status"] == "not_sent"


def test_update_email_saves_and_redisplays(client, conn, alum_id):
    response = client.post(f"/alumni/{alum_id}/email", data={"email": "jane@example.com"}, follow_redirects=False)
    assert response.status_code == 303

    page = client.get(f"/alumni/{alum_id}")
    assert "jane@example.com" in page.text
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_routes_status.py -v`
Expected: FAIL (routes don't exist yet)

- [ ] **Step 4: Update `app/main.py`**

Add `from app import status as status_module` to the existing `from app import ...` import block.

Find `_render_alum_detail` and add `outreach_status` to its context:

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
    outreach_status = status_module.get_status(conn, alum_id)
    return templates.TemplateResponse(
        "alum_detail.html",
        {
            "request": request,
            "alum": alum,
            "drafts": drafts,
            "draft_error": draft_error,
            "outreach_status": outreach_status,
        },
    )
```

Add the two new routes (near the other `/alumni/{alum_id}/...` routes):

```python
@app.post("/alumni/{alum_id}/status")
def update_status_route(
    alum_id: int,
    new_status: str = Form(...),
    conn: sqlite3.Connection = Depends(get_db),
):
    try:
        status_module.update_status(conn, alum_id, new_status)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return RedirectResponse(url=f"/alumni/{alum_id}", status_code=303)


@app.post("/alumni/{alum_id}/email")
def update_email_route(
    alum_id: int,
    email: str = Form(...),
    conn: sqlite3.Connection = Depends(get_db),
):
    alumni_module.update_email(conn, alum_id, email or None)
    return RedirectResponse(url=f"/alumni/{alum_id}", status_code=303)
```

- [ ] **Step 5: Update `templates/alum_detail.html`**

Append this section (find the right insertion point — after the alum's existing header/info, before or after the Outreach Drafts section):

```html
<h2>Outreach Status</h2>
<p>
    Email: {{ alum.email or "not set" }}
</p>
<form method="post" action="/alumni/{{ alum.id }}/email">
    <input type="text" name="email" value="{{ alum.email or '' }}" placeholder="alum@example.com">
    <button type="submit">Save Email</button>
</form>

<p>Current status: <strong>{{ outreach_status.status }}</strong></p>
<form method="post" action="/alumni/{{ alum.id }}/status">
    {% if outreach_status.status == "not_sent" %}
    <button type="submit" name="new_status" value="sent">Mark as Sent</button>
    {% elif outreach_status.status == "sent" %}
    <button type="submit" name="new_status" value="replied">They Replied</button>
    <button type="submit" name="new_status" value="interview">Got an Interview</button>
    {% elif outreach_status.status == "replied" %}
    <button type="submit" name="new_status" value="interview">Got an Interview</button>
    {% endif %}
</form>
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_routes_status.py -v`
Expected: PASS

- [ ] **Step 7: Run the full suite**

Run: `source .venv/bin/activate && python -m pytest -v`
Expected: All tests PASS.

- [ ] **Step 8: Commit**

```bash
git add app/main.py templates/alum_detail.html tests/test_routes_status.py
git commit -m "feat: add outreach status buttons and email field to alum detail page"
```

---

### Task 3: Follow-ups page

**Files:**
- Modify: `app/main.py`
- Modify: `templates/base.html`
- Create: `templates/followups.html`
- Test: `tests/test_routes_followups.py`

**Interfaces:**
- Consumes: `app.status.list_followups`
- Produces: route `GET /followups`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_routes_followups.py
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app.alumni import create_alum
from app import status


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


@pytest.fixture
def client(conn):
    def override_get_db():
        yield conn

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_followups_empty_state(client):
    response = client.get("/followups")
    assert response.status_code == 200
    assert "No follow-ups" in response.text or "no follow" in response.text.lower()


def test_followups_shows_stale_sent_alum(client, conn):
    company_id = create_company(conn, "Acme Corp", "target")
    alum_id = create_alum(conn, company_id, "Jane Doe")
    status.update_status(conn, alum_id, "sent")
    old = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    conn.execute("UPDATE outreach_status SET sent_at = ? WHERE alum_id = ?", (old, alum_id))
    conn.commit()

    response = client.get("/followups")
    assert "Jane Doe" in response.text


def test_followups_excludes_recently_sent_alum(client, conn):
    company_id = create_company(conn, "Acme Corp", "target")
    alum_id = create_alum(conn, company_id, "John Smith")
    status.update_status(conn, alum_id, "sent")

    response = client.get("/followups")
    assert "John Smith" not in response.text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_routes_followups.py -v`
Expected: FAIL (route doesn't exist)

- [ ] **Step 3: Write `templates/followups.html`**

```html
{% extends "base.html" %}
{% block content %}
<h1>Follow-ups Due</h1>
{% if followups %}
<ul>
    {% for alum in followups %}
    <li>
        <a href="/alumni/{{ alum.id }}">{{ alum.full_name }}</a>
        — sent {{ alum.status_sent_at }}, no reply yet
    </li>
    {% endfor %}
</ul>
{% else %}
<p>No follow-ups due right now.</p>
{% endif %}
{% endblock %}
```

- [ ] **Step 4: Add the route to `app/main.py`**

```python
@app.get("/followups")
def followups_route(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    followups = status_module.list_followups(conn)
    return templates.TemplateResponse(
        "followups.html", {"request": request, "followups": followups}
    )
```

- [ ] **Step 5: Add a nav link in `templates/base.html`**

Find the existing `<nav>` block and add:

```html
<a href="/followups">Follow-ups</a>
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_routes_followups.py -v`
Expected: PASS

- [ ] **Step 7: Run the full suite**

Run: `source .venv/bin/activate && python -m pytest -v`
Expected: All tests PASS.

- [ ] **Step 8: Commit**

```bash
git add app/main.py templates/base.html templates/followups.html tests/test_routes_followups.py
git commit -m "feat: add follow-ups due page"
```

---

### Task 4: Interview ranking bonus + badge

**Files:**
- Modify: `app/ranking.py`
- Modify: `templates/rankings.html`
- Test: `tests/test_ranking_interview_bonus.py`

**Interfaces:**
- Consumes: `app.status.list_company_ids_with_interview_status`
- Produces: `app.ranking.INTERVIEW_BONUS: float = 0.15`; `get_ranked_companies` now also sets a `has_interview: bool` key on every returned company dict, and adds the bonus to `weighted_score` (capped at 1.0) when `has_interview` is true and a score already exists.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_ranking_interview_bonus.py
import pytest
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app.alumni import create_alum
from app import status, ranking


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


def test_interview_status_adds_bonus_to_weighted_score(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    conn.execute(
        "UPDATE companies SET fit_score=0.5, stability_score=0.5, growth_score=0.5, brand_equity_score=0.5 WHERE id=?",
        (company_id,),
    )
    conn.commit()
    alum_id = create_alum(conn, company_id, "Jane Doe")
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "interview")

    ranked = ranking.get_ranked_companies(conn)
    company = next(c for c in ranked if c["id"] == company_id)
    assert company["has_interview"] is True
    assert abs(company["weighted_score"] - min(1.0, 0.5 + ranking.INTERVIEW_BONUS)) < 0.0001


def test_no_interview_status_no_bonus(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    conn.execute(
        "UPDATE companies SET fit_score=0.5, stability_score=0.5, growth_score=0.5, brand_equity_score=0.5 WHERE id=?",
        (company_id,),
    )
    conn.commit()
    alum_id = create_alum(conn, company_id, "Jane Doe")
    status.update_status(conn, alum_id, "sent")

    ranked = ranking.get_ranked_companies(conn)
    company = next(c for c in ranked if c["id"] == company_id)
    assert company["has_interview"] is False
    assert abs(company["weighted_score"] - 0.5) < 0.0001


def test_interview_bonus_capped_at_one(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    conn.execute(
        "UPDATE companies SET fit_score=0.95, stability_score=0.95, growth_score=0.95, brand_equity_score=0.95 WHERE id=?",
        (company_id,),
    )
    conn.commit()
    alum_id = create_alum(conn, company_id, "Jane Doe")
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "interview")

    ranked = ranking.get_ranked_companies(conn)
    company = next(c for c in ranked if c["id"] == company_id)
    assert company["weighted_score"] <= 1.0


def test_interview_status_with_no_scores_stays_unscored(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    alum_id = create_alum(conn, company_id, "Jane Doe")
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "interview")

    ranked = ranking.get_ranked_companies(conn)
    company = next(c for c in ranked if c["id"] == company_id)
    assert company["has_interview"] is True
    assert company["weighted_score"] is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_ranking_interview_bonus.py -v`
Expected: FAIL (`has_interview` key missing / `INTERVIEW_BONUS` doesn't exist)

- [ ] **Step 3: Update `app/ranking.py`**

Add the import and constant near the top:

```python
from app import status as status_module

INTERVIEW_BONUS = 0.15
```

Update `get_ranked_companies`:

```python
def get_ranked_companies(conn: sqlite3.Connection) -> list[dict]:
    weights = get_weights(conn)
    companies = list_companies(conn)
    interview_company_ids = status_module.list_company_ids_with_interview_status(conn)
    for company in companies:
        score = compute_weighted_score(
            company.get("fit_score"),
            company.get("stability_score"),
            company.get("growth_score"),
            company.get("brand_equity_score"),
            weights,
        )
        has_interview = company["id"] in interview_company_ids
        if score is not None and has_interview:
            score = min(1.0, score + INTERVIEW_BONUS)
        company["weighted_score"] = score
        company["has_interview"] = has_interview
    return sorted(
        companies,
        key=lambda c: (c["weighted_score"] is None, -(c["weighted_score"] or 0.0)),
    )
```

- [ ] **Step 4: Update `templates/rankings.html`**

Find the row that renders each company's name (inside the `{% for company in companies %}` loop) and add the badge next to it:

```html
<td>
    <a href="/companies/{{ company.id }}">{{ company.name }}</a>
    {% if company.has_interview %}🎯 Interview in progress{% endif %}
</td>
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_ranking_interview_bonus.py -v`
Expected: PASS

- [ ] **Step 6: Run the full suite**

Run: `source .venv/bin/activate && python -m pytest -v`
Expected: All tests PASS.

- [ ] **Step 7: Commit**

```bash
git add app/ranking.py templates/rankings.html tests/test_ranking_interview_bonus.py
git commit -m "feat: boost company ranking and show badge on interview status"
```

---

### Task 5: Zapier reply-detection webhook

**Files:**
- Modify: `app/main.py`
- Modify: `.env.example`
- Test: `tests/test_webhook_reply_detected.py`

**Interfaces:**
- Consumes: `app.alumni.find_alum_by_email`, `app.status.get_status`, `app.status.update_status`, `os.environ["WEBHOOK_SECRET"]`
- Produces: route `POST /webhooks/reply-detected`

- [ ] **Step 1: Add `WEBHOOK_SECRET` to `.env.example`**

```
WEBHOOK_SECRET=change-me-to-a-random-string
```

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_webhook_reply_detected.py
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app.alumni import create_alum, update_email
from app import status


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
    aid = create_alum(conn, company_id, "Jane Doe")
    update_email(conn, aid, "jane@example.com")
    return aid


@pytest.fixture
def client(conn, monkeypatch):
    monkeypatch.setenv("WEBHOOK_SECRET", "test-secret-123")

    def override_get_db():
        yield conn

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_webhook_missing_secret_returns_401(client, conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    response = client.post("/webhooks/reply-detected", json={"from_email": "jane@example.com"})
    assert response.status_code == 401
    assert status.get_status(conn, alum_id)["status"] == "sent"


def test_webhook_wrong_secret_returns_401(client, conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    response = client.post(
        "/webhooks/reply-detected",
        json={"from_email": "jane@example.com"},
        headers={"Authorization": "Bearer wrong-secret"},
    )
    assert response.status_code == 401
    assert status.get_status(conn, alum_id)["status"] == "sent"


def test_webhook_correct_secret_matching_sent_alum_advances_to_replied(client, conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    response = client.post(
        "/webhooks/reply-detected",
        json={"from_email": "jane@example.com"},
        headers={"Authorization": "Bearer test-secret-123"},
    )
    assert response.status_code == 200
    assert status.get_status(conn, alum_id)["status"] == "replied"


def test_webhook_no_matching_email_is_noop_200(client, conn):
    response = client.post(
        "/webhooks/reply-detected",
        json={"from_email": "nobody@example.com"},
        headers={"Authorization": "Bearer test-secret-123"},
    )
    assert response.status_code == 200


def test_webhook_matched_alum_not_sent_is_noop_200(client, conn, alum_id):
    # alum_id fixture's alum is still 'not_sent' — never marked sent
    response = client.post(
        "/webhooks/reply-detected",
        json={"from_email": "jane@example.com"},
        headers={"Authorization": "Bearer test-secret-123"},
    )
    assert response.status_code == 200
    assert status.get_status(conn, alum_id)["status"] == "not_sent"
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_webhook_reply_detected.py -v`
Expected: FAIL (route doesn't exist)

- [ ] **Step 4: Add the route to `app/main.py`**

```python
@app.post("/webhooks/reply-detected")
async def reply_detected_webhook(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    secret = os.environ.get("WEBHOOK_SECRET")
    auth_header = request.headers.get("Authorization", "")
    if not secret or auth_header != f"Bearer {secret}":
        raise HTTPException(status_code=401)

    body = await request.json()
    from_email = body.get("from_email")
    alum = alumni_module.find_alum_by_email(conn, from_email) if from_email else None
    if alum and status_module.get_status(conn, alum["id"])["status"] == "sent":
        status_module.update_status(conn, alum["id"], "replied")

    return {"status": "ok"}
```

`os` should already be imported in `app/main.py` (used by prior sub-projects' environment reads); if not, add `import os` near the top.

- [ ] **Step 5: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_webhook_reply_detected.py -v`
Expected: PASS

- [ ] **Step 6: Run the full suite**

Run: `source .venv/bin/activate && python -m pytest -v`
Expected: All tests PASS.

- [ ] **Step 7: Commit**

```bash
git add app/main.py .env.example tests/test_webhook_reply_detected.py
git commit -m "feat: add Zapier-facing reply-detection webhook"
```

---

### Task 6: Dockerfile + Railway deployment

**Files:**
- Create: `Dockerfile`
- Create: `.dockerignore`
- Modify: `README.md`

**Interfaces:**
- Consumes: nothing new from the app's Python code
- Produces: a buildable, runnable container image

- [ ] **Step 1: Write `Dockerfile`**

```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY templates/ ./templates/
COPY static/ ./static/

ENV DB_PATH=/data/app.db
ENV SCREENSHOT_DIR=/data/screenshots

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

- [ ] **Step 2: Write `.dockerignore`**

```
.venv/
data/
.git/
.superpowers/
__pycache__/
*.pyc
.pytest_cache/
.env
```

- [ ] **Step 3: Build the image locally**

Run: `docker build -t alumni-networking-app .`
Expected: Build completes successfully with no errors.

- [ ] **Step 4: Smoke-test the container**

Run:
```bash
docker run --rm -d -p 8001:8000 \
  -e ANTHROPIC_API_KEY=sk-ant-placeholder \
  -e WEBHOOK_SECRET=test-secret \
  --name alumni-app-smoketest \
  alumni-networking-app
sleep 2
curl -f http://localhost:8001/health
docker stop alumni-app-smoketest
```
Expected: `curl` returns `{"status":"ok"}` and the container stops cleanly. (The `/data` directory is ephemeral in this local smoke test since no volume is mounted — that's expected here; Railway's persistent volume is configured separately, outside this repo, per the deployment steps below.)

- [ ] **Step 5: Update `README.md`**

Add a "Deploying to Railway" section:

```markdown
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
```

- [ ] **Step 6: Commit**

```bash
git add Dockerfile .dockerignore README.md
git commit -m "feat: add Dockerfile and Railway deployment instructions"
```

---

## Post-plan note

This plan covers the Application Tracking sub-project, including the
Railway deployment and Zapier webhook. The actual Railway project
creation, environment variable entry, and Zapier Zap configuration are
manual steps outside this codebase (no CLI credentials are available in
this environment to automate them) — a step-by-step walkthrough for those
is provided separately once this plan is implemented and the code is
ready to deploy. Blind-spot analysis and job posting surfacing remain
separate future sub-projects.
