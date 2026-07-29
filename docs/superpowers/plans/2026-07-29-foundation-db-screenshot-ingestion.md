# Foundation: DB + Screenshot Ingestion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local FastAPI + SQLite web app that lets the user add target companies (manually or via screenshot) and add alumni exclusively via LinkedIn-screenshot upload, with human-reviewed Claude-vision extraction before anything commits to the database.

**Architecture:** Python 3 / FastAPI backend, SQLite storage via stdlib `sqlite3` (no ORM), Jinja2 server-rendered templates, Claude API (vision) for screenshot field extraction behind a thin, mockable module boundary.

**Tech Stack:** Python 3.11+, FastAPI, uvicorn, Jinja2, python-multipart, `anthropic` SDK, pytest, httpx (for FastAPI TestClient).

## Global Constraints

- Storage is local SQLite only — no external database.
- Nothing writes to `alumni`/`companies` tables from a screenshot until the user confirms the extracted fields in the review UI.
- No live Anthropic API calls in the test suite — all extraction tests mock the API boundary.
- Anthropic API key is read from environment / local `.env`, never committed to git.
- Schema matches `docs/superpowers/specs/2026-07-29-foundation-db-screenshot-ingestion-design.md` exactly (table/column names below are authoritative).

---

## File Structure

```
app/
  __init__.py
  db.py            # connection + schema init
  schema.sql       # DDL
  companies.py     # company data access
  alumni.py        # alumni + education + experience data access
  duplicates.py     # duplicate detection for alumni
  screenshots.py    # screenshot file storage + record lifecycle
  extraction.py     # Claude vision extraction (mockable boundary)
  main.py           # FastAPI app + routes
templates/
  base.html
  companies.html
  company_detail.html
  alum_detail.html
  upload.html
  review.html
static/
  style.css
tests/
  conftest.py
  test_db.py
  test_companies.py
  test_alumni.py
  test_duplicates.py
  test_screenshots.py
  test_extraction.py
  test_routes_companies.py
  test_routes_ingestion.py
  test_integration_ingestion_flow.py
data/                # gitignored: app.db, screenshots/
requirements.txt
.env.example
.gitignore
README.md
```

---

### Task 1: Project scaffolding

**Files:**
- Create: `requirements.txt`
- Create: `.env.example`
- Create: `.gitignore`
- Create: `app/__init__.py`
- Create: `app/main.py`
- Test: `tests/test_routes_health.py`

**Interfaces:**
- Consumes: nothing
- Produces: FastAPI app instance `app.main.app`, importable and runnable with `uvicorn app.main:app`.

- [ ] **Step 1: Create `requirements.txt`**

```
fastapi==0.115.0
uvicorn==0.32.0
jinja2==3.1.4
python-multipart==0.0.12
anthropic==0.39.0
pytest==8.3.3
httpx==0.27.2
```

- [ ] **Step 2: Create `.env.example`**

```
ANTHROPIC_API_KEY=sk-ant-your-key-here
DB_PATH=./data/app.db
SCREENSHOT_DIR=./data/screenshots
```

- [ ] **Step 3: Create `.gitignore`**

```
data/
.env
__pycache__/
*.pyc
.pytest_cache/
```

- [ ] **Step 4: Create `app/__init__.py`** (empty file)

- [ ] **Step 5: Write minimal `app/main.py`**

```python
from fastapi import FastAPI

app = FastAPI(title="Alumni Networking App")


@app.get("/health")
def health():
    return {"status": "ok"}
```

- [ ] **Step 6: Write the failing test**

```python
# tests/test_routes_health.py
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_health_endpoint_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 7: Install deps and run test**

Run: `pip install -r requirements.txt && pytest tests/test_routes_health.py -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add requirements.txt .env.example .gitignore app/__init__.py app/main.py tests/test_routes_health.py
git commit -m "chore: scaffold FastAPI project"
```

---

### Task 2: SQLite schema + connection module

**Files:**
- Create: `app/schema.sql`
- Create: `app/db.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Consumes: `os.environ["DB_PATH"]` (falls back to `./data/app.db`)
- Produces: `get_connection() -> sqlite3.Connection` (row_factory set to `sqlite3.Row`, foreign keys enabled), `init_db(conn: sqlite3.Connection) -> None`.

- [ ] **Step 1: Write `app/schema.sql`**

```sql
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('target', 'prospect')),
    industry TEXT,
    notes TEXT,
    stability_score REAL,
    growth_score REAL,
    brand_equity_score REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alumni (
    id INTEGER PRIMARY KEY,
    company_id INTEGER NOT NULL REFERENCES companies(id),
    full_name TEXT NOT NULL,
    linkedin_url TEXT,
    current_title TEXT,
    connection_context TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alumni_education (
    id INTEGER PRIMARY KEY,
    alum_id INTEGER NOT NULL REFERENCES alumni(id),
    school TEXT NOT NULL,
    degree TEXT,
    grad_year INTEGER
);

CREATE TABLE IF NOT EXISTS alumni_experience (
    id INTEGER PRIMARY KEY,
    alum_id INTEGER NOT NULL REFERENCES alumni(id),
    company_name TEXT NOT NULL,
    title TEXT,
    start_date TEXT,
    end_date TEXT
);

CREATE TABLE IF NOT EXISTS screenshots (
    id INTEGER PRIMARY KEY,
    alum_id INTEGER REFERENCES alumni(id),
    company_id INTEGER REFERENCES companies(id),
    file_path TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    raw_extracted_json TEXT,
    extraction_status TEXT NOT NULL CHECK (extraction_status IN ('pending', 'parsed', 'reviewed', 'error')),
    error_message TEXT
);
```

- [ ] **Step 2: Write `app/db.py`**

```python
import os
import sqlite3
from pathlib import Path

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or os.environ.get("DB_PATH", "./data/app.db")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    with open(SCHEMA_PATH) as f:
        conn.executescript(f.read())
    conn.commit()
```

- [ ] **Step 3: Write the failing test**

```python
# tests/test_db.py
import sqlite3
from app.db import get_connection, init_db


def test_init_db_creates_all_tables(tmp_path):
    conn = get_connection(str(tmp_path / "test.db"))
    init_db(conn)

    tables = {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert {
        "companies",
        "alumni",
        "alumni_education",
        "alumni_experience",
        "screenshots",
    }.issubset(tables)
```

- [ ] **Step 4: Run test to verify it fails, then passes**

Run: `pytest tests/test_db.py -v`
Expected: PASS (schema.sql already correct from step 1 — confirm no typos)

- [ ] **Step 5: Commit**

```bash
git add app/schema.sql app/db.py tests/test_db.py
git commit -m "feat: add SQLite schema and connection module"
```

---

### Task 3: Company data access

**Files:**
- Create: `app/companies.py`
- Test: `tests/test_companies.py`

**Interfaces:**
- Consumes: `app.db.get_connection`, `app.db.init_db`
- Produces:
  - `create_company(conn, name: str, status: str, industry: str | None = None, notes: str | None = None) -> int`
  - `get_company(conn, company_id: int) -> dict | None`
  - `list_companies(conn) -> list[dict]`
  - `find_company_by_name(conn, name: str) -> dict | None`
  - `update_company_scores(conn, company_id: int, stability_score: float | None = None, growth_score: float | None = None, brand_equity_score: float | None = None) -> None`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_companies.py
import pytest
from app.db import get_connection, init_db
from app.companies import (
    create_company,
    get_company,
    list_companies,
    find_company_by_name,
    update_company_scores,
)


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


def test_create_and_get_company(conn):
    company_id = create_company(conn, "Acme Corp", "target", industry="Software")
    company = get_company(conn, company_id)
    assert company["name"] == "Acme Corp"
    assert company["status"] == "target"
    assert company["industry"] == "Software"


def test_list_companies_returns_all(conn):
    create_company(conn, "Acme Corp", "target")
    create_company(conn, "Globex", "prospect")
    companies = list_companies(conn)
    assert {c["name"] for c in companies} == {"Acme Corp", "Globex"}


def test_find_company_by_name_case_insensitive(conn):
    create_company(conn, "Acme Corp", "target")
    found = find_company_by_name(conn, "acme corp")
    assert found is not None
    assert found["name"] == "Acme Corp"


def test_find_company_by_name_no_match_returns_none(conn):
    assert find_company_by_name(conn, "Nonexistent") is None


def test_update_company_scores(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    update_company_scores(conn, company_id, stability_score=0.8, growth_score=0.6)
    company = get_company(conn, company_id)
    assert company["stability_score"] == 0.8
    assert company["growth_score"] == 0.6
    assert company["brand_equity_score"] is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_companies.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.companies'`

- [ ] **Step 3: Write `app/companies.py`**

```python
import sqlite3
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_company(
    conn: sqlite3.Connection,
    name: str,
    status: str,
    industry: str | None = None,
    notes: str | None = None,
) -> int:
    now = _now()
    cur = conn.execute(
        """
        INSERT INTO companies (name, status, industry, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (name, status, industry, notes, now, now),
    )
    conn.commit()
    return cur.lastrowid


def get_company(conn: sqlite3.Connection, company_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM companies WHERE id = ?", (company_id,)
    ).fetchone()
    return dict(row) if row else None


def list_companies(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT * FROM companies ORDER BY name").fetchall()
    return [dict(row) for row in rows]


def find_company_by_name(conn: sqlite3.Connection, name: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM companies WHERE LOWER(name) = LOWER(?)", (name,)
    ).fetchone()
    return dict(row) if row else None


def update_company_scores(
    conn: sqlite3.Connection,
    company_id: int,
    stability_score: float | None = None,
    growth_score: float | None = None,
    brand_equity_score: float | None = None,
) -> None:
    conn.execute(
        """
        UPDATE companies
        SET stability_score = COALESCE(?, stability_score),
            growth_score = COALESCE(?, growth_score),
            brand_equity_score = COALESCE(?, brand_equity_score),
            updated_at = ?
        WHERE id = ?
        """,
        (stability_score, growth_score, brand_equity_score, _now(), company_id),
    )
    conn.commit()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_companies.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/companies.py tests/test_companies.py
git commit -m "feat: add company data access layer"
```

---

### Task 4: Alumni data access (with education + experience)

**Files:**
- Create: `app/alumni.py`
- Test: `tests/test_alumni.py`

**Interfaces:**
- Consumes: `app.db.get_connection`, `app.db.init_db`, `app.companies.create_company`
- Produces:
  - `create_alum(conn, company_id: int, full_name: str, linkedin_url: str | None = None, current_title: str | None = None, connection_context: str | None = None) -> int`
  - `add_education(conn, alum_id: int, school: str, degree: str | None = None, grad_year: int | None = None) -> int`
  - `add_experience(conn, alum_id: int, company_name: str, title: str | None = None, start_date: str | None = None, end_date: str | None = None) -> int`
  - `get_alum(conn, alum_id: int) -> dict | None` — dict includes `"education": list[dict]` and `"experience": list[dict]` keys.
  - `list_alumni(conn, company_id: int | None = None) -> list[dict]`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_alumni.py
import pytest
from app.db import get_connection, init_db
from app.companies import create_company
from app.alumni import create_alum, add_education, add_experience, get_alum, list_alumni


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def company_id(conn):
    return create_company(conn, "Acme Corp", "target")


def test_create_and_get_alum(conn, company_id):
    alum_id = create_alum(
        conn,
        company_id,
        "Jane Doe",
        linkedin_url="https://linkedin.com/in/janedoe",
        current_title="Senior Engineer",
        connection_context="Met at alumni mixer",
    )
    alum = get_alum(conn, alum_id)
    assert alum["full_name"] == "Jane Doe"
    assert alum["company_id"] == company_id
    assert alum["education"] == []
    assert alum["experience"] == []


def test_alum_includes_education_and_experience(conn, company_id):
    alum_id = create_alum(conn, company_id, "Jane Doe")
    add_education(conn, alum_id, "State University", degree="BS Computer Science", grad_year=2015)
    add_experience(conn, alum_id, "Prior Co", title="Junior Engineer", start_date="2015-06", end_date="2018-01")

    alum = get_alum(conn, alum_id)
    assert len(alum["education"]) == 1
    assert alum["education"][0]["school"] == "State University"
    assert len(alum["experience"]) == 1
    assert alum["experience"][0]["company_name"] == "Prior Co"


def test_list_alumni_filters_by_company_id(conn):
    company_a = create_company(conn, "Acme Corp", "target")
    company_b = create_company(conn, "Globex", "target")
    create_alum(conn, company_a, "Jane Doe")
    create_alum(conn, company_b, "John Smith")

    acme_alumni = list_alumni(conn, company_id=company_a)
    assert [a["full_name"] for a in acme_alumni] == ["Jane Doe"]

    all_alumni = list_alumni(conn)
    assert len(all_alumni) == 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_alumni.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.alumni'`

- [ ] **Step 3: Write `app/alumni.py`**

```python
import sqlite3
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_alum(
    conn: sqlite3.Connection,
    company_id: int,
    full_name: str,
    linkedin_url: str | None = None,
    current_title: str | None = None,
    connection_context: str | None = None,
) -> int:
    now = _now()
    cur = conn.execute(
        """
        INSERT INTO alumni (company_id, full_name, linkedin_url, current_title, connection_context, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (company_id, full_name, linkedin_url, current_title, connection_context, now, now),
    )
    conn.commit()
    return cur.lastrowid


def add_education(
    conn: sqlite3.Connection,
    alum_id: int,
    school: str,
    degree: str | None = None,
    grad_year: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO alumni_education (alum_id, school, degree, grad_year) VALUES (?, ?, ?, ?)",
        (alum_id, school, degree, grad_year),
    )
    conn.commit()
    return cur.lastrowid


def add_experience(
    conn: sqlite3.Connection,
    alum_id: int,
    company_name: str,
    title: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO alumni_experience (alum_id, company_name, title, start_date, end_date) VALUES (?, ?, ?, ?, ?)",
        (alum_id, company_name, title, start_date, end_date),
    )
    conn.commit()
    return cur.lastrowid


def get_alum(conn: sqlite3.Connection, alum_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM alumni WHERE id = ?", (alum_id,)).fetchone()
    if not row:
        return None
    alum = dict(row)
    alum["education"] = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM alumni_education WHERE alum_id = ?", (alum_id,)
        ).fetchall()
    ]
    alum["experience"] = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM alumni_experience WHERE alum_id = ?", (alum_id,)
        ).fetchall()
    ]
    return alum


def list_alumni(conn: sqlite3.Connection, company_id: int | None = None) -> list[dict]:
    if company_id is not None:
        rows = conn.execute(
            "SELECT * FROM alumni WHERE company_id = ? ORDER BY full_name", (company_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM alumni ORDER BY full_name").fetchall()
    return [dict(row) for row in rows]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_alumni.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/alumni.py tests/test_alumni.py
git commit -m "feat: add alumni data access layer with education and experience"
```

---

### Task 5: Duplicate detection

**Files:**
- Create: `app/duplicates.py`
- Test: `tests/test_duplicates.py`

**Interfaces:**
- Consumes: `app.alumni.list_alumni`
- Produces: `find_duplicate_alum(conn, full_name: str, company_id: int, linkedin_url: str | None = None) -> dict | None`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_duplicates.py
import pytest
from app.db import get_connection, init_db
from app.companies import create_company
from app.alumni import create_alum
from app.duplicates import find_duplicate_alum


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def company_id(conn):
    return create_company(conn, "Acme Corp", "target")


def test_exact_linkedin_url_match(conn, company_id):
    create_alum(conn, company_id, "Jane Doe", linkedin_url="https://linkedin.com/in/janedoe")
    dup = find_duplicate_alum(conn, "Jane D.", company_id, linkedin_url="https://linkedin.com/in/janedoe")
    assert dup is not None
    assert dup["full_name"] == "Jane Doe"


def test_fuzzy_name_match_within_same_company(conn, company_id):
    create_alum(conn, company_id, "Jane Doe")
    dup = find_duplicate_alum(conn, "Jane Doe", company_id, linkedin_url=None)
    assert dup is not None


def test_no_match_returns_none(conn, company_id):
    create_alum(conn, company_id, "Jane Doe")
    dup = find_duplicate_alum(conn, "Totally Different Person", company_id, linkedin_url=None)
    assert dup is None


def test_same_name_different_company_no_match(conn):
    company_a = create_company(conn, "Acme Corp", "target")
    company_b = create_company(conn, "Globex", "target")
    create_alum(conn, company_a, "Jane Doe")
    dup = find_duplicate_alum(conn, "Jane Doe", company_b, linkedin_url=None)
    assert dup is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_duplicates.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.duplicates'`

- [ ] **Step 3: Write `app/duplicates.py`**

```python
import sqlite3
from difflib import SequenceMatcher

from app.alumni import list_alumni

NAME_MATCH_THRESHOLD = 0.85


def _normalized(name: str) -> str:
    return " ".join(name.strip().lower().split())


def find_duplicate_alum(
    conn: sqlite3.Connection,
    full_name: str,
    company_id: int,
    linkedin_url: str | None = None,
) -> dict | None:
    if linkedin_url:
        row = conn.execute(
            "SELECT * FROM alumni WHERE linkedin_url = ?", (linkedin_url,)
        ).fetchone()
        if row:
            return dict(row)

    candidate = _normalized(full_name)
    for alum in list_alumni(conn, company_id=company_id):
        existing = _normalized(alum["full_name"])
        if SequenceMatcher(None, candidate, existing).ratio() >= NAME_MATCH_THRESHOLD:
            return alum
    return None
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_duplicates.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/duplicates.py tests/test_duplicates.py
git commit -m "feat: add duplicate alum detection"
```

---

### Task 6: Screenshot storage module

**Files:**
- Create: `app/screenshots.py`
- Test: `tests/test_screenshots.py`

**Interfaces:**
- Consumes: `os.environ["SCREENSHOT_DIR"]` (falls back to `./data/screenshots`)
- Produces:
  - `save_screenshot_file(file_bytes: bytes, original_filename: str) -> str` — returns saved file path
  - `create_screenshot_record(conn, file_path: str, alum_id: int | None = None, company_id: int | None = None) -> int` — inserts with `extraction_status='pending'`
  - `update_screenshot_extraction(conn, screenshot_id: int, raw_extracted_json: str | None, status: str, error_message: str | None = None) -> None`
  - `get_screenshot(conn, screenshot_id: int) -> dict | None`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_screenshots.py
import os
import pytest
from app.db import get_connection, init_db
from app.companies import create_company
from app.screenshots import (
    save_screenshot_file,
    create_screenshot_record,
    update_screenshot_extraction,
    get_screenshot,
)


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


@pytest.fixture(autouse=True)
def screenshot_dir(tmp_path, monkeypatch):
    d = tmp_path / "screenshots"
    monkeypatch.setenv("SCREENSHOT_DIR", str(d))
    return d


def test_save_screenshot_file_writes_to_disk(screenshot_dir):
    path = save_screenshot_file(b"fake-image-bytes", "profile.png")
    assert os.path.exists(path)
    with open(path, "rb") as f:
        assert f.read() == b"fake-image-bytes"


def test_create_and_get_screenshot_record_defaults_to_pending(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    screenshot_id = create_screenshot_record(conn, "/tmp/fake.png", company_id=company_id)
    record = get_screenshot(conn, screenshot_id)
    assert record["extraction_status"] == "pending"
    assert record["company_id"] == company_id
    assert record["alum_id"] is None


def test_update_screenshot_extraction_to_parsed(conn):
    screenshot_id = create_screenshot_record(conn, "/tmp/fake.png")
    update_screenshot_extraction(conn, screenshot_id, raw_extracted_json='{"full_name": "Jane"}', status="parsed")
    record = get_screenshot(conn, screenshot_id)
    assert record["extraction_status"] == "parsed"
    assert record["raw_extracted_json"] == '{"full_name": "Jane"}'


def test_update_screenshot_extraction_to_error(conn):
    screenshot_id = create_screenshot_record(conn, "/tmp/fake.png")
    update_screenshot_extraction(conn, screenshot_id, raw_extracted_json=None, status="error", error_message="API timeout")
    record = get_screenshot(conn, screenshot_id)
    assert record["extraction_status"] == "error"
    assert record["error_message"] == "API timeout"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_screenshots.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.screenshots'`

- [ ] **Step 3: Write `app/screenshots.py`**

```python
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_screenshot_file(file_bytes: bytes, original_filename: str) -> str:
    directory = os.environ.get("SCREENSHOT_DIR", "./data/screenshots")
    Path(directory).mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid.uuid4()}-{original_filename}"
    path = str(Path(directory) / safe_name)
    with open(path, "wb") as f:
        f.write(file_bytes)
    return path


def create_screenshot_record(
    conn: sqlite3.Connection,
    file_path: str,
    alum_id: int | None = None,
    company_id: int | None = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO screenshots (alum_id, company_id, file_path, uploaded_at, extraction_status)
        VALUES (?, ?, ?, ?, 'pending')
        """,
        (alum_id, company_id, file_path, _now()),
    )
    conn.commit()
    return cur.lastrowid


def update_screenshot_extraction(
    conn: sqlite3.Connection,
    screenshot_id: int,
    raw_extracted_json: str | None,
    status: str,
    error_message: str | None = None,
) -> None:
    conn.execute(
        """
        UPDATE screenshots
        SET raw_extracted_json = ?, extraction_status = ?, error_message = ?
        WHERE id = ?
        """,
        (raw_extracted_json, status, error_message, screenshot_id),
    )
    conn.commit()


def get_screenshot(conn: sqlite3.Connection, screenshot_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM screenshots WHERE id = ?", (screenshot_id,)
    ).fetchone()
    return dict(row) if row else None
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_screenshots.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/screenshots.py tests/test_screenshots.py
git commit -m "feat: add screenshot file storage and record lifecycle"
```

---

### Task 7: Claude vision extraction module

**Files:**
- Create: `app/extraction.py`
- Test: `tests/test_extraction.py`

**Interfaces:**
- Consumes: `os.environ["ANTHROPIC_API_KEY"]`, `anthropic.Anthropic` client
- Produces:
  - `extract_alum_fields(image_bytes: bytes, media_type: str) -> dict` — keys: `full_name`, `linkedin_url`, `current_title`, `connection_context_guess`, `education` (list of `{school, degree, grad_year}`), `experience` (list of `{company_name, title, start_date, end_date}`)
  - `extract_company_fields(image_bytes: bytes, media_type: str) -> dict` — keys: `name`, `industry`, `notes`
  - `_call_claude(image_bytes: bytes, media_type: str, prompt: str) -> str` — internal boundary, monkeypatched in tests so no live API calls occur.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_extraction.py
import json
import pytest
from app import extraction


def test_extract_alum_fields_parses_claude_response(monkeypatch):
    fake_response = json.dumps({
        "full_name": "Jane Doe",
        "linkedin_url": "https://linkedin.com/in/janedoe",
        "current_title": "Senior Engineer",
        "connection_context_guess": None,
        "education": [{"school": "State University", "degree": "BS CS", "grad_year": 2015}],
        "experience": [{"company_name": "Prior Co", "title": "Junior Engineer", "start_date": "2015-06", "end_date": "2018-01"}],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_response)

    result = extraction.extract_alum_fields(b"fake-bytes", "image/png")

    assert result["full_name"] == "Jane Doe"
    assert result["education"][0]["school"] == "State University"
    assert result["experience"][0]["company_name"] == "Prior Co"


def test_extract_company_fields_parses_claude_response(monkeypatch):
    fake_response = json.dumps({"name": "Acme Corp", "industry": "Software", "notes": "Series C"})
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_response)

    result = extraction.extract_company_fields(b"fake-bytes", "image/png")

    assert result["name"] == "Acme Corp"
    assert result["industry"] == "Software"


def test_extract_alum_fields_raises_on_malformed_json(monkeypatch):
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: "not json")

    with pytest.raises(extraction.ExtractionError):
        extraction.extract_alum_fields(b"fake-bytes", "image/png")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_extraction.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.extraction'`

- [ ] **Step 3: Write `app/extraction.py`**

```python
import base64
import json
import os

import anthropic

MODEL = "claude-sonnet-5"

ALUM_PROMPT = """You are extracting structured data from a screenshot of a LinkedIn profile.
Return ONLY a JSON object (no markdown fences, no commentary) with exactly these keys:
full_name (string), linkedin_url (string or null), current_title (string or null),
connection_context_guess (string or null), education (array of objects with school, degree, grad_year),
experience (array of objects with company_name, title, start_date, end_date).
If a field is not visible in the screenshot, use null (or an empty array for education/experience)."""

COMPANY_PROMPT = """You are extracting structured data from a screenshot of a company's LinkedIn or
website page. Return ONLY a JSON object (no markdown fences, no commentary) with exactly these keys:
name (string), industry (string or null), notes (string or null, any other relevant context visible).
If a field is not visible in the screenshot, use null."""


class ExtractionError(Exception):
    pass


def _call_claude(image_bytes: bytes, media_type: str, prompt: str) -> str:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    encoded = base64.standard_b64encode(image_bytes).decode("utf-8")
    message = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": media_type, "data": encoded},
                    },
                    {"type": "text", "text": prompt},
                ],
            }
        ],
    )
    return message.content[0].text


def _parse_json_response(raw: str) -> dict:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise ExtractionError(f"Claude returned non-JSON response: {raw!r}") from e


def extract_alum_fields(image_bytes: bytes, media_type: str) -> dict:
    raw = _call_claude(image_bytes, media_type, ALUM_PROMPT)
    return _parse_json_response(raw)


def extract_company_fields(image_bytes: bytes, media_type: str) -> dict:
    raw = _call_claude(image_bytes, media_type, COMPANY_PROMPT)
    return _parse_json_response(raw)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_extraction.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add app/extraction.py tests/test_extraction.py
git commit -m "feat: add Claude vision extraction module"
```

---

### Task 8: Company routes + templates (manual entry, list, detail)

**Files:**
- Create: `templates/base.html`
- Create: `templates/companies.html`
- Create: `templates/company_detail.html`
- Modify: `app/main.py`
- Test: `tests/test_routes_companies.py`

**Interfaces:**
- Consumes: `app.db.get_connection`, `app.db.init_db`, `app.companies.*`, `app.alumni.list_alumni`
- Produces: routes `GET /companies`, `POST /companies`, `GET /companies/{company_id}` on `app.main.app`. Adds a FastAPI dependency `get_db()` yielding a `sqlite3.Connection` (used by all subsequent route tasks).

- [ ] **Step 1: Write `templates/base.html`**

```html
<!DOCTYPE html>
<html>
<head>
    <title>{% block title %}Alumni Networking{% endblock %}</title>
    <link rel="stylesheet" href="/static/style.css">
</head>
<body>
    <nav><a href="/companies">Companies</a></nav>
    <main>{% block content %}{% endblock %}</main>
</body>
</html>
```

- [ ] **Step 2: Write `templates/companies.html`**

```html
{% extends "base.html" %}
{% block content %}
<h1>Target Companies</h1>
<form method="post" action="/companies">
    <input name="name" placeholder="Company name" required>
    <select name="status">
        <option value="target">Target</option>
        <option value="prospect">Prospect</option>
    </select>
    <input name="industry" placeholder="Industry (optional)">
    <button type="submit">Add Company</button>
</form>
<ul>
    {% for company in companies %}
    <li><a href="/companies/{{ company.id }}">{{ company.name }}</a> ({{ company.status }})</li>
    {% endfor %}
</ul>
{% endblock %}
```

- [ ] **Step 3: Write `templates/company_detail.html`**

```html
{% extends "base.html" %}
{% block content %}
<h1>{{ company.name }}</h1>
<p>Status: {{ company.status }} | Industry: {{ company.industry or "—" }}</p>
<h2>Alumni</h2>
<ul>
    {% for alum in alumni %}
    <li><a href="/alumni/{{ alum.id }}">{{ alum.full_name }}</a> — {{ alum.current_title or "—" }}</li>
    {% endfor %}
</ul>
{% endblock %}
```

- [ ] **Step 4: Create `static/style.css`** (minimal, non-empty so the mount doesn't 404 in tests)

```css
body { font-family: sans-serif; max-width: 800px; margin: 2rem auto; }
nav { margin-bottom: 1rem; }
```

- [ ] **Step 5: Write the failing tests**

```python
# tests/test_routes_companies.py
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db


@pytest.fixture
def client(tmp_path):
    conn = get_connection(str(tmp_path / "test.db"))
    init_db(conn)

    def override_get_db():
        yield conn

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()
    conn.close()


def test_get_companies_empty_list(client):
    response = client.get("/companies")
    assert response.status_code == 200
    assert "Target Companies" in response.text


def test_post_companies_creates_company(client):
    response = client.post("/companies", data={"name": "Acme Corp", "status": "target", "industry": "Software"}, follow_redirects=False)
    assert response.status_code == 303

    list_response = client.get("/companies")
    assert "Acme Corp" in list_response.text


def test_get_company_detail_shows_alumni(client):
    client.post("/companies", data={"name": "Acme Corp", "status": "target"})
    companies_page = client.get("/companies")
    assert "Acme Corp" in companies_page.text

    detail = client.get("/companies/1")
    assert detail.status_code == 200
    assert "Acme Corp" in detail.text
```

- [ ] **Step 6: Run tests to verify they fail**

Run: `pytest tests/test_routes_companies.py -v`
Expected: FAIL (routes and `get_db` don't exist yet)

- [ ] **Step 7: Update `app/main.py`**

```python
import os
import sqlite3

from fastapi import FastAPI, Form, Depends
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.db import get_connection, init_db
from app import companies as companies_module
from app import alumni as alumni_module

app = FastAPI(title="Alumni Networking App")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

_startup_conn = get_connection()
init_db(_startup_conn)
_startup_conn.close()


def get_db():
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/companies")
def list_companies_route(request, conn: sqlite3.Connection = Depends(get_db)):
    companies = companies_module.list_companies(conn)
    return templates.TemplateResponse("companies.html", {"request": request, "companies": companies})


@app.post("/companies")
def create_company_route(
    name: str = Form(...),
    status: str = Form(...),
    industry: str = Form(None),
    conn: sqlite3.Connection = Depends(get_db),
):
    companies_module.create_company(conn, name, status, industry=industry or None)
    return RedirectResponse(url="/companies", status_code=303)


@app.get("/companies/{company_id}")
def company_detail_route(company_id: int, request, conn: sqlite3.Connection = Depends(get_db)):
    company = companies_module.get_company(conn, company_id)
    alumni = alumni_module.list_alumni(conn, company_id=company_id)
    return templates.TemplateResponse(
        "company_detail.html", {"request": request, "company": company, "alumni": alumni}
    )
```

Note: FastAPI route handlers that render templates need `Request` typed explicitly. Fix the `request` parameters:

```python
from fastapi import Request
```

and change every `request` parameter to `request: Request`.

- [ ] **Step 8: Run tests to verify they pass**

Run: `pytest tests/test_routes_companies.py -v`
Expected: PASS

- [ ] **Step 9: Commit**

```bash
git add templates/base.html templates/companies.html templates/company_detail.html static/style.css app/main.py tests/test_routes_companies.py
git commit -m "feat: add company list, create, and detail routes"
```

---

### Task 9: Screenshot upload + review + confirm routes (alumni and companies)

**Files:**
- Create: `templates/upload.html`
- Create: `templates/review.html`
- Create: `templates/alum_detail.html`
- Modify: `app/main.py`
- Test: `tests/test_routes_ingestion.py`

**Interfaces:**
- Consumes: `app.screenshots.*`, `app.extraction.extract_alum_fields`, `app.extraction.extract_company_fields`, `app.duplicates.find_duplicate_alum`, `app.alumni.create_alum`, `app.alumni.add_education`, `app.alumni.add_experience`, `app.companies.create_company`, `app.companies.get_company`
- Produces: routes `GET /upload`, `POST /screenshots/upload`, `GET /screenshots/{id}/review`, `POST /screenshots/{id}/confirm`, `GET /alumni/{alum_id}`

- [ ] **Step 1: Write `templates/upload.html`**

```html
{% extends "base.html" %}
{% block content %}
<h1>Upload Screenshot</h1>
<form method="post" action="/screenshots/upload" enctype="multipart/form-data">
    <label>Target type:
        <select name="target_type">
            <option value="alum">New Alum</option>
            <option value="company">Company Enrichment</option>
        </select>
    </label>
    <label>Company: <select name="company_id">
        {% for company in companies %}
        <option value="{{ company.id }}">{{ company.name }}</option>
        {% endfor %}
    </select></label>
    <input type="file" name="file" accept="image/*" required>
    <button type="submit">Upload</button>
</form>
{% endblock %}
```

- [ ] **Step 2: Write `templates/review.html`**

```html
{% extends "base.html" %}
{% block content %}
<h1>Review Extraction</h1>
{% if screenshot.extraction_status == "error" %}
<p class="error">Extraction failed: {{ screenshot.error_message }}</p>
{% else %}
<form method="post" action="/screenshots/{{ screenshot.id }}/confirm">
    <label>Full name: <input name="full_name" value="{{ extracted.full_name or '' }}"></label>
    <label>LinkedIn URL: <input name="linkedin_url" value="{{ extracted.linkedin_url or '' }}"></label>
    <label>Current title: <input name="current_title" value="{{ extracted.current_title or '' }}"></label>
    <label>Connection context: <input name="connection_context" value="{{ extracted.connection_context_guess or '' }}"></label>
    <button type="submit">Confirm and Save</button>
</form>
{% endif %}
{% endblock %}
```

- [ ] **Step 3: Write `templates/alum_detail.html`**

```html
{% extends "base.html" %}
{% block content %}
<h1>{{ alum.full_name }}</h1>
<p>{{ alum.current_title or "—" }} at <a href="/companies/{{ alum.company_id }}">company</a></p>
<p>{{ alum.connection_context or "" }}</p>
<h2>Education</h2>
<ul>{% for e in alum.education %}<li>{{ e.school }} — {{ e.degree or "" }} ({{ e.grad_year or "?" }})</li>{% endfor %}</ul>
<h2>Experience</h2>
<ul>{% for e in alum.experience %}<li>{{ e.company_name }} — {{ e.title or "" }} ({{ e.start_date or "?" }} to {{ e.end_date or "present" }})</li>{% endfor %}</ul>
{% endblock %}
```

- [ ] **Step 4: Write the failing tests**

```python
# tests/test_routes_ingestion.py
import json
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db
from app.companies import create_company
from app import extraction


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def client(conn, tmp_path, monkeypatch):
    monkeypatch.setenv("SCREENSHOT_DIR", str(tmp_path / "screenshots"))

    def override_get_db():
        yield conn

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_upload_alum_screenshot_creates_pending_then_parsed_record(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    fake_extraction = json.dumps({
        "full_name": "Jane Doe",
        "linkedin_url": "https://linkedin.com/in/janedoe",
        "current_title": "Senior Engineer",
        "connection_context_guess": None,
        "education": [],
        "experience": [],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)

    response = client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/screenshots/1/review"

    review = client.get("/screenshots/1/review")
    assert review.status_code == 200
    assert "Jane Doe" in review.text


def test_confirm_review_creates_alum_and_marks_reviewed(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    fake_extraction = json.dumps({
        "full_name": "Jane Doe", "linkedin_url": None, "current_title": "Senior Engineer",
        "connection_context_guess": None, "education": [], "experience": [],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)
    client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
    )

    confirm = client.post(
        "/screenshots/1/confirm",
        data={"full_name": "Jane Doe", "linkedin_url": "", "current_title": "Senior Engineer", "connection_context": ""},
        follow_redirects=False,
    )
    assert confirm.status_code == 303

    alum_detail = client.get("/alumni/1")
    assert "Jane Doe" in alum_detail.text


def test_upload_with_extraction_error_shows_error_in_review(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    monkeypatch.setattr(
        extraction, "_call_claude", lambda image_bytes, media_type, prompt: "not json"
    )

    client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
    )

    review = client.get("/screenshots/1/review")
    assert "Extraction failed" in review.text
```

- [ ] **Step 5: Run tests to verify they fail**

Run: `pytest tests/test_routes_ingestion.py -v`
Expected: FAIL (routes don't exist yet)

- [ ] **Step 6: Add routes to `app/main.py`**

Append to `app/main.py` (imports to add at top: `from fastapi import UploadFile, File`; `import json`; `from app import screenshots as screenshots_module`; `from app import extraction`; `from app import duplicates as duplicates_module`):

```python
@app.get("/upload")
def upload_form_route(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    companies = companies_module.list_companies(conn)
    return templates.TemplateResponse("upload.html", {"request": request, "companies": companies})


@app.post("/screenshots/upload")
async def upload_screenshot_route(
    target_type: str = Form(...),
    company_id: int = Form(...),
    file: UploadFile = File(...),
    conn: sqlite3.Connection = Depends(get_db),
):
    file_bytes = await file.read()
    file_path = screenshots_module.save_screenshot_file(file_bytes, file.filename)

    if target_type == "company":
        screenshot_id = screenshots_module.create_screenshot_record(conn, file_path, company_id=company_id)
    else:
        screenshot_id = screenshots_module.create_screenshot_record(conn, file_path, alum_id=None, company_id=company_id)

    media_type = file.content_type or "image/png"
    try:
        if target_type == "company":
            extracted = extraction.extract_company_fields(file_bytes, media_type)
        else:
            extracted = extraction.extract_alum_fields(file_bytes, media_type)
        screenshots_module.update_screenshot_extraction(
            conn, screenshot_id, json.dumps(extracted), status="parsed"
        )
    except extraction.ExtractionError as e:
        screenshots_module.update_screenshot_extraction(
            conn, screenshot_id, None, status="error", error_message=str(e)
        )

    return RedirectResponse(url=f"/screenshots/{screenshot_id}/review", status_code=303)


@app.get("/screenshots/{screenshot_id}/review")
def review_screenshot_route(screenshot_id: int, request: Request, conn: sqlite3.Connection = Depends(get_db)):
    screenshot = screenshots_module.get_screenshot(conn, screenshot_id)
    extracted = json.loads(screenshot["raw_extracted_json"]) if screenshot["raw_extracted_json"] else {}
    return templates.TemplateResponse(
        "review.html", {"request": request, "screenshot": screenshot, "extracted": extracted}
    )


@app.post("/screenshots/{screenshot_id}/confirm")
def confirm_screenshot_route(
    screenshot_id: int,
    full_name: str = Form(...),
    linkedin_url: str = Form(None),
    current_title: str = Form(None),
    connection_context: str = Form(None),
    conn: sqlite3.Connection = Depends(get_db),
):
    screenshot = screenshots_module.get_screenshot(conn, screenshot_id)
    company_id = screenshot["company_id"]

    duplicate = duplicates_module.find_duplicate_alum(
        conn, full_name, company_id, linkedin_url=linkedin_url or None
    )
    if duplicate:
        alum_id = duplicate["id"]
    else:
        alum_id = alumni_module.create_alum(
            conn,
            company_id,
            full_name,
            linkedin_url=linkedin_url or None,
            current_title=current_title or None,
            connection_context=connection_context or None,
        )

    screenshots_module.update_screenshot_extraction(
        conn, screenshot_id, screenshot["raw_extracted_json"], status="reviewed"
    )
    return RedirectResponse(url=f"/alumni/{alum_id}", status_code=303)


@app.get("/alumni/{alum_id}")
def alum_detail_route(alum_id: int, request: Request, conn: sqlite3.Connection = Depends(get_db)):
    alum = alumni_module.get_alum(conn, alum_id)
    return templates.TemplateResponse("alum_detail.html", {"request": request, "alum": alum})
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `pytest tests/test_routes_ingestion.py -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add templates/upload.html templates/review.html templates/alum_detail.html app/main.py tests/test_routes_ingestion.py
git commit -m "feat: add screenshot upload, review, and confirm flow"
```

---

### Task 10: Full integration test + README

**Files:**
- Test: `tests/test_integration_ingestion_flow.py`
- Create: `README.md`

**Interfaces:**
- Consumes: everything above.
- Produces: nothing new — this is an end-to-end regression test plus setup docs.

- [ ] **Step 1: Write the integration test**

```python
# tests/test_integration_ingestion_flow.py
import json
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db
from app import extraction


@pytest.fixture
def client(tmp_path, monkeypatch):
    conn = get_connection(str(tmp_path / "test.db"))
    init_db(conn)
    monkeypatch.setenv("SCREENSHOT_DIR", str(tmp_path / "screenshots"))

    def override_get_db():
        yield conn

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()
    conn.close()


def test_end_to_end_manual_company_then_alum_screenshot(client, monkeypatch):
    # 1. Manually create a target company
    client.post("/companies", data={"name": "Acme Corp", "status": "target", "industry": "Software"})
    companies_page = client.get("/companies")
    assert "Acme Corp" in companies_page.text

    # 2. Upload a screenshot for a new alum at that company
    fake_extraction = json.dumps({
        "full_name": "Jane Doe",
        "linkedin_url": "https://linkedin.com/in/janedoe",
        "current_title": "Senior Engineer",
        "connection_context_guess": "Alumni group",
        "education": [{"school": "State University", "degree": "BS CS", "grad_year": 2015}],
        "experience": [{"company_name": "Prior Co", "title": "Junior Engineer", "start_date": "2015-06", "end_date": "2018-01"}],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)

    upload = client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": "1"},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
        follow_redirects=False,
    )
    assert upload.status_code == 303

    # 3. Review shows extracted fields
    review = client.get("/screenshots/1/review")
    assert "Jane Doe" in review.text
    assert "Senior Engineer" in review.text

    # 4. Confirm commits to the database
    confirm = client.post(
        "/screenshots/1/confirm",
        data={
            "full_name": "Jane Doe",
            "linkedin_url": "https://linkedin.com/in/janedoe",
            "current_title": "Senior Engineer",
            "connection_context": "Alumni group",
        },
        follow_redirects=False,
    )
    assert confirm.status_code == 303

    # 5. Alum appears on the company detail page
    company_detail = client.get("/companies/1")
    assert "Jane Doe" in company_detail.text

    # 6. Re-uploading the same person is caught as a duplicate, not a second alum
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)
    client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": "1"},
        files={"file": ("profile2.png", b"fake-bytes-2", "image/png")},
    )
    second_confirm = client.post(
        "/screenshots/2/confirm",
        data={
            "full_name": "Jane Doe",
            "linkedin_url": "https://linkedin.com/in/janedoe",
            "current_title": "Senior Engineer",
            "connection_context": "Alumni group",
        },
        follow_redirects=False,
    )
    assert second_confirm.headers["location"] == "/alumni/1"  # same alum, not a new id
```

- [ ] **Step 2: Run test to verify it fails or passes**

Run: `pytest tests/test_integration_ingestion_flow.py -v`
Expected: PASS if Tasks 1–9 were implemented correctly. If it fails, debug against the specific assertion that broke rather than rewriting the flow.

- [ ] **Step 3: Run the full test suite**

Run: `pytest -v`
Expected: All tests PASS.

- [ ] **Step 4: Write `README.md`**

```markdown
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
```

- [ ] **Step 5: Commit**

```bash
git add tests/test_integration_ingestion_flow.py README.md
git commit -m "test: add end-to-end ingestion integration test and README"
```

---

## Post-plan note

This plan covers the Foundation sub-project only. Ranking, outreach
generation, application tracking/follow-ups, blind-spot analysis, and job
posting surfacing are separate sub-projects, each requiring its own
brainstorming → spec → plan cycle before implementation, per
`docs/superpowers/specs/2026-07-29-foundation-db-screenshot-ingestion-design.md`.
