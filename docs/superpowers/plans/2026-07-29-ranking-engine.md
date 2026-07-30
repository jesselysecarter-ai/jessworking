# Ranking Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add resume storage, Claude-researched company scoring (fit/stability/growth/brand-equity with rationale), and a weighted, user-adjustable ranked company list to the existing Foundation app.

**Architecture:** Extends the existing Python/FastAPI/SQLite app from the Foundation sub-project. New `resume` and `ranking_weights` tables plus a migration adding score/rationale columns to the existing `companies` table. One new Claude API call boundary (`app/scoring.py`) mirroring `app/extraction.py`'s mockable pattern, with web search enabled.

**Tech Stack:** Same as Foundation — Python 3.11, FastAPI, stdlib `sqlite3`, Jinja2, `anthropic` SDK, pytest, httpx.

## Global Constraints

- No live Anthropic API calls in the test suite — all scoring tests mock the API boundary, same pattern as `app/extraction.py::_call_claude`.
- The migration adding columns to `companies` must be safe to run against an existing database that already has rows (Foundation's schema, already in production use by this app).
- Weights are stored as-is but normalized (divided by their sum) at computation time — do not require them to sum to exactly 1 in storage.
- A failed `score_company` call for one company must never prevent the `/rankings` page from rendering the rest of the list.
- Run tests via `source .venv/bin/activate && python -m pytest -v` (not bare `pytest` — the project's rootdir/import setup requires the `-m` form, per Foundation's established convention).
- Use `str | None` union syntax (Python 3.10+, matching the rest of the codebase) — the project runs on a Python 3.11 venv at `.venv/`.

---

## File Structure

```
app/
  db.py            # MODIFY: add run_migrations(conn), call it after init_db
  schema.sql        # MODIFY: add resume, ranking_weights tables + default weights row
  resume.py         # NEW: get_resume, save_resume
  scoring.py         # NEW: score_company, ScoringError, _call_claude_research
  ranking.py         # NEW: weighted-score math, staleness check, weights CRUD, get_ranked_companies
  main.py            # MODIFY: add /resume, /rankings routes
templates/
  base.html          # MODIFY: add nav links
  resume.html         # NEW
  rankings.html        # NEW
tests/
  test_db_migrations.py   # NEW
  test_resume.py            # NEW
  test_scoring.py            # NEW
  test_ranking.py             # NEW
  test_routes_ranking.py       # NEW
```

---

### Task 1: Database migration + resume table + ranking_weights table

**Files:**
- Modify: `app/schema.sql`
- Modify: `app/db.py`
- Create: `app/resume.py`
- Test: `tests/test_db_migrations.py`
- Test: `tests/test_resume.py`

**Interfaces:**
- Consumes: `app.db.get_connection`
- Produces:
  - `app.db.run_migrations(conn: sqlite3.Connection) -> None` — safe to call repeatedly; adds any missing columns to `companies`.
  - `app.resume.get_resume(conn) -> dict | None`
  - `app.resume.save_resume(conn, raw_text: str) -> None`

- [ ] **Step 1: Add new tables to `app/schema.sql`** (append to the existing file, after the `screenshots` table)

```sql
CREATE TABLE IF NOT EXISTS resume (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    raw_text TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ranking_weights (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    weight_fit REAL NOT NULL DEFAULT 0.3333,
    weight_stability_growth REAL NOT NULL DEFAULT 0.3333,
    weight_brand_equity REAL NOT NULL DEFAULT 0.3334
);

INSERT OR IGNORE INTO ranking_weights (id, weight_fit, weight_stability_growth, weight_brand_equity)
VALUES (1, 0.3333, 0.3333, 0.3334);
```

- [ ] **Step 2: Write the failing migration test**

```python
# tests/test_db_migrations.py
import pytest
from app.db import get_connection, init_db, run_migrations


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


def test_run_migrations_adds_score_columns_to_companies(conn):
    run_migrations(conn)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(companies)")}
    assert {
        "fit_score",
        "fit_rationale",
        "stability_rationale",
        "growth_rationale",
        "brand_equity_rationale",
        "scores_updated_at",
    }.issubset(columns)


def test_run_migrations_is_idempotent(conn):
    run_migrations(conn)
    run_migrations(conn)  # must not raise
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(companies)")]
    assert columns.count("fit_score") == 1


def test_run_migrations_creates_default_ranking_weights_row(conn):
    run_migrations(conn)
    row = conn.execute("SELECT * FROM ranking_weights WHERE id = 1").fetchone()
    assert row is not None
    assert abs(row["weight_fit"] - 0.3333) < 0.0001


def test_init_db_creates_resume_and_ranking_weights_tables(conn):
    tables = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"resume", "ranking_weights"}.issubset(tables)
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_db_migrations.py -v`
Expected: FAIL — `ImportError: cannot import name 'run_migrations'` and the new tables don't exist yet (schema.sql not yet updated in a way `init_db` picks up — actually schema.sql edits from Step 1 ARE picked up by `init_db` immediately since it re-reads the file; only `run_migrations` import will fail first). Confirm the failure is for the reason you expect.

- [ ] **Step 4: Add `run_migrations` to `app/db.py`**

Add this function to the existing `app/db.py` (do not remove `get_connection`/`init_db`):

```python
_COMPANY_SCORE_COLUMNS = {
    "fit_score": "REAL",
    "fit_rationale": "TEXT",
    "stability_rationale": "TEXT",
    "growth_rationale": "TEXT",
    "brand_equity_rationale": "TEXT",
    "scores_updated_at": "TEXT",
}


def run_migrations(conn: sqlite3.Connection) -> None:
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(companies)")}
    for column, sql_type in _COMPANY_SCORE_COLUMNS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE companies ADD COLUMN {column} {sql_type}")
    conn.commit()
```

Add `import sqlite3` at the top if not already present (it already is, from Task 2 of the Foundation plan).

- [ ] **Step 5: Run migration tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_db_migrations.py -v`
Expected: PASS

- [ ] **Step 6: Write the failing resume tests**

```python
# tests/test_resume.py
import pytest
from app.db import get_connection, init_db, run_migrations
from app.resume import get_resume, save_resume


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


def test_get_resume_returns_none_when_not_saved(conn):
    assert get_resume(conn) is None


def test_save_and_get_resume(conn):
    save_resume(conn, "Experienced software engineer...")
    resume = get_resume(conn)
    assert resume["raw_text"] == "Experienced software engineer..."


def test_save_resume_overwrites_previous(conn):
    save_resume(conn, "First version")
    save_resume(conn, "Second version")
    resume = get_resume(conn)
    assert resume["raw_text"] == "Second version"
```

- [ ] **Step 7: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_resume.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.resume'`

- [ ] **Step 8: Write `app/resume.py`**

```python
import sqlite3
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_resume(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute("SELECT * FROM resume WHERE id = 1").fetchone()
    return dict(row) if row else None


def save_resume(conn: sqlite3.Connection, raw_text: str) -> None:
    conn.execute(
        """
        INSERT INTO resume (id, raw_text, updated_at) VALUES (1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET raw_text = excluded.raw_text, updated_at = excluded.updated_at
        """,
        (raw_text, _now()),
    )
    conn.commit()
```

- [ ] **Step 9: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_resume.py tests/test_db_migrations.py -v`
Expected: PASS (all)

- [ ] **Step 10: Run the full existing suite to confirm no regression**

Run: `source .venv/bin/activate && python -m pytest -v`
Expected: All prior Foundation tests still PASS, plus the new ones.

- [ ] **Step 11: Commit**

```bash
git add app/schema.sql app/db.py app/resume.py tests/test_db_migrations.py tests/test_resume.py
git commit -m "feat: add resume storage and companies score-column migration"
```

---

### Task 2: Company scoring via Claude (fit + stability + growth + brand equity)

**Files:**
- Create: `app/scoring.py`
- Test: `tests/test_scoring.py`

**Interfaces:**
- Consumes: `app.db.get_connection`, `app.db.init_db`, `app.db.run_migrations`, `app.companies.create_company`, `app.resume.save_resume`
- Produces:
  - `class ScoringError(Exception)`
  - `_call_claude_research(company_name: str, industry: str | None, notes: str | None, resume_text: str | None) -> str` — internal boundary, mockable in tests.
  - `score_company(conn, company_id: int) -> dict` — raises `ScoringError` on failure; on success, writes the parsed fields to the company's row (`fit_score`, `fit_rationale`, `stability_score`, `stability_rationale`, `growth_score`, `growth_rationale`, `brand_equity_score`, `brand_equity_rationale`, `scores_updated_at`) and returns the parsed dict.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_scoring.py
import json
import pytest
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company, get_company
from app.resume import save_resume
from app import scoring


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


@pytest.fixture
def company_id(conn):
    return create_company(conn, "Acme Corp", "target", industry="Software")


FAKE_RESEARCH_RESPONSE = json.dumps({
    "fit_score": 0.8,
    "fit_rationale": "Strong backend experience matches their stack.",
    "stability_score": 0.7,
    "stability_rationale": "Profitable for 5+ years.",
    "growth_score": 0.6,
    "growth_rationale": "Steady headcount growth.",
    "brand_equity_score": 0.9,
    "brand_equity_rationale": "Well-known in the industry.",
})


def test_score_company_writes_scores_to_company_row(conn, company_id, monkeypatch):
    monkeypatch.setattr(
        scoring, "_call_claude_research",
        lambda company_name, industry, notes, resume_text: FAKE_RESEARCH_RESPONSE,
    )

    result = scoring.score_company(conn, company_id)

    assert result["fit_score"] == 0.8
    company = get_company(conn, company_id)
    assert company["fit_score"] == 0.8
    assert company["stability_rationale"] == "Profitable for 5+ years."
    assert company["scores_updated_at"] is not None


def test_score_company_passes_resume_text_when_present(conn, company_id, monkeypatch):
    save_resume(conn, "10 years of Python experience")
    captured = {}

    def fake_call(company_name, industry, notes, resume_text):
        captured["resume_text"] = resume_text
        return FAKE_RESEARCH_RESPONSE

    monkeypatch.setattr(scoring, "_call_claude_research", fake_call)
    scoring.score_company(conn, company_id)

    assert captured["resume_text"] == "10 years of Python experience"


def test_score_company_passes_none_resume_text_when_absent(conn, company_id, monkeypatch):
    captured = {}

    def fake_call(company_name, industry, notes, resume_text):
        captured["resume_text"] = resume_text
        return FAKE_RESEARCH_RESPONSE

    monkeypatch.setattr(scoring, "_call_claude_research", fake_call)
    scoring.score_company(conn, company_id)

    assert captured["resume_text"] is None


def test_score_company_raises_scoring_error_on_malformed_json(conn, company_id, monkeypatch):
    monkeypatch.setattr(
        scoring, "_call_claude_research",
        lambda company_name, industry, notes, resume_text: "not json",
    )

    with pytest.raises(scoring.ScoringError):
        scoring.score_company(conn, company_id)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_scoring.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.scoring'`

- [ ] **Step 3: Write `app/scoring.py`**

```python
import json
import os
from datetime import datetime, timezone

import anthropic

from app.companies import get_company
from app.resume import get_resume

MODEL = "claude-sonnet-5"

RESEARCH_PROMPT_TEMPLATE = """You are researching a company to help a job seeker evaluate it as a target.
Use web search to find current, factual information about "{company_name}"
(industry: {industry}; notes: {notes}).

{resume_section}

Return ONLY a JSON object (no markdown fences, no commentary) with exactly these keys:
fit_score (0.0-1.0 or null if no resume was provided), fit_rationale (one sentence or null),
stability_score (0.0-1.0, based on financial stability/tenure in market), stability_rationale (one sentence),
growth_score (0.0-1.0, based on headcount/revenue growth trends), growth_rationale (one sentence),
brand_equity_score (0.0-1.0, based on industry reputation and career longevity value), brand_equity_rationale (one sentence)."""


class ScoringError(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _call_claude_research(
    company_name: str,
    industry: str | None,
    notes: str | None,
    resume_text: str | None,
) -> str:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resume_section = (
        f"The candidate's resume:\n{resume_text}"
        if resume_text
        else "No resume was provided — set fit_score and fit_rationale to null."
    )
    prompt = RESEARCH_PROMPT_TEMPLATE.format(
        company_name=company_name,
        industry=industry or "unknown",
        notes=notes or "none",
        resume_section=resume_section,
    )
    message = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        tools=[{"type": "web_search_20250305", "name": "web_search"}],
        messages=[{"role": "user", "content": prompt}],
    )
    return message.content[-1].text


def score_company(conn, company_id: int) -> dict:
    company = get_company(conn, company_id)
    resume = get_resume(conn)
    resume_text = resume["raw_text"] if resume else None

    raw = _call_claude_research(
        company["name"], company["industry"], company["notes"], resume_text
    )
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ScoringError(f"Claude returned non-JSON response: {raw!r}") from e

    conn.execute(
        """
        UPDATE companies
        SET fit_score = ?, fit_rationale = ?,
            stability_score = ?, stability_rationale = ?,
            growth_score = ?, growth_rationale = ?,
            brand_equity_score = ?, brand_equity_rationale = ?,
            scores_updated_at = ?
        WHERE id = ?
        """,
        (
            parsed.get("fit_score"), parsed.get("fit_rationale"),
            parsed.get("stability_score"), parsed.get("stability_rationale"),
            parsed.get("growth_score"), parsed.get("growth_rationale"),
            parsed.get("brand_equity_score"), parsed.get("brand_equity_rationale"),
            _now(), company_id,
        ),
    )
    conn.commit()
    return parsed
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_scoring.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/scoring.py tests/test_scoring.py
git commit -m "feat: add Claude-researched company scoring"
```

---

### Task 3: Weighted ranking computation

**Files:**
- Create: `app/ranking.py`
- Test: `tests/test_ranking.py`

**Interfaces:**
- Consumes: `app.db.get_connection`, `app.db.init_db`, `app.db.run_migrations`, `app.companies.create_company`, `app.companies.list_companies`
- Produces:
  - `STALE_THRESHOLD_DAYS: int = 7`
  - `is_stale(scores_updated_at: str | None) -> bool`
  - `get_weights(conn) -> dict` — keys `weight_fit`, `weight_stability_growth`, `weight_brand_equity`
  - `update_weights(conn, weight_fit: float, weight_stability_growth: float, weight_brand_equity: float) -> None`
  - `compute_weighted_score(fit_score, stability_score, growth_score, brand_equity_score, weights: dict) -> float | None` — `None` if all four inputs are `None`
  - `get_ranked_companies(conn) -> list[dict]` — every company, each with a `weighted_score` key, sorted descending (companies with `weighted_score is None` sort last, original order preserved among themselves)

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_ranking.py
from datetime import datetime, timedelta, timezone
import pytest
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app import ranking


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


def test_is_stale_true_for_none():
    assert ranking.is_stale(None) is True


def test_is_stale_true_for_old_timestamp():
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    assert ranking.is_stale(old) is True


def test_is_stale_false_for_recent_timestamp():
    recent = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    assert ranking.is_stale(recent) is False


def test_get_weights_returns_defaults(conn):
    weights = ranking.get_weights(conn)
    assert abs(weights["weight_fit"] - 0.3333) < 0.0001


def test_update_and_get_weights(conn):
    ranking.update_weights(conn, 0.5, 0.3, 0.2)
    weights = ranking.get_weights(conn)
    assert weights["weight_fit"] == 0.5
    assert weights["weight_stability_growth"] == 0.3
    assert weights["weight_brand_equity"] == 0.2


def test_compute_weighted_score_all_present():
    weights = {"weight_fit": 1, "weight_stability_growth": 1, "weight_brand_equity": 1}
    score = ranking.compute_weighted_score(
        fit_score=0.9, stability_score=0.6, growth_score=0.4, brand_equity_score=0.5,
        weights=weights,
    )
    # normalized weights are 1/3 each; stability_growth avg = 0.5
    expected = (1 / 3) * 0.9 + (1 / 3) * 0.5 + (1 / 3) * 0.5
    assert abs(score - expected) < 0.0001


def test_compute_weighted_score_all_none_returns_none():
    weights = {"weight_fit": 1, "weight_stability_growth": 1, "weight_brand_equity": 1}
    score = ranking.compute_weighted_score(
        fit_score=None, stability_score=None, growth_score=None, brand_equity_score=None,
        weights=weights,
    )
    assert score is None


def test_compute_weighted_score_partial_treats_missing_as_zero():
    weights = {"weight_fit": 1, "weight_stability_growth": 0, "weight_brand_equity": 0}
    score = ranking.compute_weighted_score(
        fit_score=0.9, stability_score=None, growth_score=None, brand_equity_score=None,
        weights=weights,
    )
    assert abs(score - 0.9) < 0.0001


def test_get_ranked_companies_sorts_descending_and_unscored_last(conn):
    high = create_company(conn, "HighScorer", "target")
    low = create_company(conn, "LowScorer", "target")
    unscored = create_company(conn, "Unscored", "target")

    conn.execute(
        "UPDATE companies SET fit_score=0.9, stability_score=0.9, growth_score=0.9, brand_equity_score=0.9 WHERE id=?",
        (high,),
    )
    conn.execute(
        "UPDATE companies SET fit_score=0.1, stability_score=0.1, growth_score=0.1, brand_equity_score=0.1 WHERE id=?",
        (low,),
    )
    conn.commit()

    ranked = ranking.get_ranked_companies(conn)
    names_in_order = [c["name"] for c in ranked]
    assert names_in_order == ["HighScorer", "LowScorer", "Unscored"]
    assert ranked[0]["weighted_score"] > ranked[1]["weighted_score"]
    assert ranked[2]["weighted_score"] is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_ranking.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.ranking'`

- [ ] **Step 3: Write `app/ranking.py`**

```python
import sqlite3
from datetime import datetime, timedelta, timezone

from app.companies import list_companies

STALE_THRESHOLD_DAYS = 7


def is_stale(scores_updated_at: str | None) -> bool:
    if scores_updated_at is None:
        return True
    updated = datetime.fromisoformat(scores_updated_at)
    return datetime.now(timezone.utc) - updated > timedelta(days=STALE_THRESHOLD_DAYS)


def get_weights(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT * FROM ranking_weights WHERE id = 1").fetchone()
    return dict(row)


def update_weights(
    conn: sqlite3.Connection,
    weight_fit: float,
    weight_stability_growth: float,
    weight_brand_equity: float,
) -> None:
    conn.execute(
        """
        UPDATE ranking_weights
        SET weight_fit = ?, weight_stability_growth = ?, weight_brand_equity = ?
        WHERE id = 1
        """,
        (weight_fit, weight_stability_growth, weight_brand_equity),
    )
    conn.commit()


def compute_weighted_score(
    fit_score: float | None,
    stability_score: float | None,
    growth_score: float | None,
    brand_equity_score: float | None,
    weights: dict,
) -> float | None:
    if fit_score is None and stability_score is None and growth_score is None and brand_equity_score is None:
        return None

    total_weight = (
        weights["weight_fit"] + weights["weight_stability_growth"] + weights["weight_brand_equity"]
    )
    if total_weight == 0:
        return None

    stability_growth_values = [v for v in (stability_score, growth_score) if v is not None]
    stability_growth = sum(stability_growth_values) / len(stability_growth_values) if stability_growth_values else 0.0

    w_fit = weights["weight_fit"] / total_weight
    w_stability_growth = weights["weight_stability_growth"] / total_weight
    w_brand = weights["weight_brand_equity"] / total_weight

    return (
        w_fit * (fit_score or 0.0)
        + w_stability_growth * stability_growth
        + w_brand * (brand_equity_score or 0.0)
    )


def get_ranked_companies(conn: sqlite3.Connection) -> list[dict]:
    weights = get_weights(conn)
    companies = list_companies(conn)
    for company in companies:
        company["weighted_score"] = compute_weighted_score(
            company.get("fit_score"),
            company.get("stability_score"),
            company.get("growth_score"),
            company.get("brand_equity_score"),
            weights,
        )
    return sorted(
        companies,
        key=lambda c: (c["weighted_score"] is None, -(c["weighted_score"] or 0.0)),
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_ranking.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/ranking.py tests/test_ranking.py
git commit -m "feat: add weighted ranking computation"
```

---

### Task 4: Resume and rankings routes + templates

**Files:**
- Create: `templates/resume.html`
- Create: `templates/rankings.html`
- Modify: `templates/base.html`
- Modify: `app/main.py`
- Test: `tests/test_routes_ranking.py`

**Interfaces:**
- Consumes: `app.resume.get_resume`, `app.resume.save_resume`, `app.scoring.score_company`, `app.scoring.ScoringError`, `app.ranking.get_ranked_companies`, `app.ranking.get_weights`, `app.ranking.update_weights`, `app.ranking.is_stale`, `app.db.run_migrations`
- Produces: routes `GET /resume`, `POST /resume`, `GET /rankings`, `POST /rankings/weights` on `app.main.app`

- [ ] **Step 1: Update `app/main.py`'s startup migration call**

Find the existing startup block (from Foundation):

```python
_startup_conn = get_connection()
init_db(_startup_conn)
_startup_conn.close()
```

Replace with:

```python
_startup_conn = get_connection()
init_db(_startup_conn)
run_migrations(_startup_conn)
_startup_conn.close()
```

Add `run_migrations` to the existing `from app.db import get_connection, init_db` import line, and add these imports near the top alongside the other `app.` imports:

```python
from app import resume as resume_module
from app import scoring
from app import ranking as ranking_module
```

- [ ] **Step 2: Write `templates/resume.html`**

```html
{% extends "base.html" %}
{% block content %}
<h1>Resume</h1>
<form method="post" action="/resume">
    <textarea name="raw_text" rows="20" cols="80" placeholder="Paste your resume text here">{{ resume.raw_text if resume else "" }}</textarea>
    <br>
    <button type="submit">Save</button>
</form>
{% endblock %}
```

- [ ] **Step 3: Write `templates/rankings.html`**

```html
{% extends "base.html" %}
{% block content %}
<h1>Ranked Companies</h1>

{% if scoring_errors %}
<ul class="error">
    {% for err in scoring_errors %}
    <li>Failed to score {{ err.company_name }}: {{ err.message }}</li>
    {% endfor %}
</ul>
{% endif %}

<form method="post" action="/rankings/weights">
    <label>Fit: <input type="number" step="0.01" name="weight_fit" value="{{ weights.weight_fit }}"></label>
    <label>Stability/Growth: <input type="number" step="0.01" name="weight_stability_growth" value="{{ weights.weight_stability_growth }}"></label>
    <label>Brand Equity: <input type="number" step="0.01" name="weight_brand_equity" value="{{ weights.weight_brand_equity }}"></label>
    <button type="submit">Update Weights</button>
</form>

<table>
    <tr><th>Company</th><th>Weighted Score</th><th>Fit</th><th>Stability</th><th>Growth</th><th>Brand Equity</th></tr>
    {% for company in companies %}
    <tr>
        <td><a href="/companies/{{ company.id }}">{{ company.name }}</a></td>
        <td>{{ "%.3f"|format(company.weighted_score) if company.weighted_score is not none else "not yet scored" }}</td>
        <td title="{{ company.fit_rationale or '' }}">{{ company.fit_score if company.fit_score is not none else "-" }}</td>
        <td title="{{ company.stability_rationale or '' }}">{{ company.stability_score if company.stability_score is not none else "-" }}</td>
        <td title="{{ company.growth_rationale or '' }}">{{ company.growth_score if company.growth_score is not none else "-" }}</td>
        <td title="{{ company.brand_equity_rationale or '' }}">{{ company.brand_equity_score if company.brand_equity_score is not none else "-" }}</td>
    </tr>
    {% endfor %}
</table>
{% endblock %}
```

- [ ] **Step 4: Update `templates/base.html`'s nav**

Find:

```html
<nav><a href="/companies">Companies</a></nav>
```

Replace with:

```html
<nav>
    <a href="/companies">Companies</a>
    <a href="/upload">Upload Screenshot</a>
    <a href="/resume">Resume</a>
    <a href="/rankings">Rankings</a>
</nav>
```

(This also fixes the pre-existing gap, noted in the Foundation final review, that `/upload` had no nav link.)

- [ ] **Step 5: Write the failing tests**

```python
# tests/test_routes_ranking.py
import json
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app import scoring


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


def test_get_resume_empty(client):
    response = client.get("/resume")
    assert response.status_code == 200


def test_post_resume_saves_and_redisplays(client):
    response = client.post("/resume", data={"raw_text": "My resume text"}, follow_redirects=False)
    assert response.status_code == 303

    page = client.get("/resume")
    assert "My resume text" in page.text


FAKE_RESEARCH_RESPONSE = json.dumps({
    "fit_score": 0.8, "fit_rationale": "Good fit.",
    "stability_score": 0.7, "stability_rationale": "Stable.",
    "growth_score": 0.6, "growth_rationale": "Growing.",
    "brand_equity_score": 0.9, "brand_equity_rationale": "Well known.",
})


def test_rankings_scores_unscored_companies_and_renders(client, conn, monkeypatch):
    create_company(conn, "Acme Corp", "target")
    monkeypatch.setattr(
        scoring, "_call_claude_research",
        lambda company_name, industry, notes, resume_text: FAKE_RESEARCH_RESPONSE,
    )

    response = client.get("/rankings")

    assert response.status_code == 200
    assert "Acme Corp" in response.text
    assert "0.8" in response.text or "0.800" in response.text


def test_rankings_survives_one_company_scoring_failure(client, conn, monkeypatch):
    create_company(conn, "GoodCo", "target")
    create_company(conn, "BadCo", "target")

    def flaky(company_name, industry, notes, resume_text):
        if company_name == "BadCo":
            raise RuntimeError("simulated API failure")
        return FAKE_RESEARCH_RESPONSE

    monkeypatch.setattr(scoring, "_call_claude_research", flaky)

    response = client.get("/rankings")

    assert response.status_code == 200
    assert "GoodCo" in response.text
    assert "BadCo" in response.text
    assert "Failed to score BadCo" in response.text


def test_post_rankings_weights_updates_and_redirects(client):
    response = client.post(
        "/rankings/weights",
        data={"weight_fit": "0.5", "weight_stability_growth": "0.3", "weight_brand_equity": "0.2"},
        follow_redirects=False,
    )
    assert response.status_code == 303

    page = client.get("/rankings")
    assert response.status_code in (200, 303)
```

- [ ] **Step 6: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_routes_ranking.py -v`
Expected: FAIL (routes don't exist yet)

- [ ] **Step 7: Add routes to `app/main.py`**

```python
@app.get("/resume")
def resume_form_route(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    resume = resume_module.get_resume(conn)
    return templates.TemplateResponse("resume.html", {"request": request, "resume": resume})


@app.post("/resume")
def save_resume_route(raw_text: str = Form(...), conn: sqlite3.Connection = Depends(get_db)):
    resume_module.save_resume(conn, raw_text)
    return RedirectResponse(url="/resume", status_code=303)


@app.get("/rankings")
def rankings_route(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    scoring_errors = []
    for company in companies_module.list_companies(conn):
        if ranking_module.is_stale(company.get("scores_updated_at")):
            try:
                scoring.score_company(conn, company["id"])
            except scoring.ScoringError as e:
                scoring_errors.append({"company_name": company["name"], "message": str(e)})
            except Exception as e:
                scoring_errors.append({"company_name": company["name"], "message": str(e)})

    companies = ranking_module.get_ranked_companies(conn)
    weights = ranking_module.get_weights(conn)
    return templates.TemplateResponse(
        "rankings.html",
        {"request": request, "companies": companies, "weights": weights, "scoring_errors": scoring_errors},
    )


@app.post("/rankings/weights")
def update_weights_route(
    weight_fit: float = Form(...),
    weight_stability_growth: float = Form(...),
    weight_brand_equity: float = Form(...),
    conn: sqlite3.Connection = Depends(get_db),
):
    ranking_module.update_weights(conn, weight_fit, weight_stability_growth, weight_brand_equity)
    return RedirectResponse(url="/rankings", status_code=303)
```

Note: the `except Exception` clause (beyond `ScoringError`) exists because `_call_claude_research` can raise other exceptions (e.g. `RuntimeError` in the test, or `anthropic.APIError` in production) that aren't wrapped as `ScoringError` — the route must catch broadly here to satisfy the "one failure doesn't break the page" requirement, mirroring the Foundation `_run_extraction_and_store` pattern.

- [ ] **Step 8: Run tests to verify they pass**

Run: `source .venv/bin/activate && python -m pytest tests/test_routes_ranking.py -v`
Expected: PASS

- [ ] **Step 9: Run the full suite**

Run: `source .venv/bin/activate && python -m pytest -v`
Expected: All tests PASS (Foundation's + this sub-project's).

- [ ] **Step 10: Commit**

```bash
git add templates/resume.html templates/rankings.html templates/base.html app/main.py tests/test_routes_ranking.py
git commit -m "feat: add resume and rankings routes"
```

---

## Post-plan note

This plan covers the Ranking Engine sub-project only. Outreach generation,
application tracking/follow-ups, blind-spot analysis, and job posting
surfacing remain separate sub-projects, each requiring its own
brainstorming → spec → plan cycle before implementation, per
`docs/superpowers/specs/2026-07-29-ranking-engine-design.md`.
