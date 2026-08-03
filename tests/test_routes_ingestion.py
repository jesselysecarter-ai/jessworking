import json
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app import extraction
from app import apollo


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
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
    assert response.headers["location"] == "/screenshots/1/review?target_type=alum"

    review = client.get("/screenshots/1/review?target_type=alum")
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
        data={
            "target_type": "alum",
            "full_name": "Jane Doe",
            "linkedin_url": "",
            "current_title": "Senior Engineer",
            "connection_context": "",
        },
        follow_redirects=False,
    )
    assert confirm.status_code == 303

    alum_detail = client.get("/alumni/1")
    assert "Jane Doe" in alum_detail.text


def test_confirm_new_alum_auto_populates_email_via_apollo(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    fake_extraction = json.dumps({
        "full_name": "Jane Doe", "linkedin_url": None, "current_title": "Senior Engineer",
        "connection_context_guess": None, "education": [], "experience": [],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)
    monkeypatch.setattr(apollo, "find_email", lambda full_name, company_name: "jane@acmecorp.com")
    client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
    )

    client.post(
        "/screenshots/1/confirm",
        data={
            "target_type": "alum",
            "full_name": "Jane Doe",
            "linkedin_url": "",
            "current_title": "Senior Engineer",
            "connection_context": "",
        },
    )

    alum_detail = client.get("/alumni/1")
    assert "jane@acmecorp.com" in alum_detail.text


def test_confirm_new_alum_apollo_lookup_failure_does_not_block_save(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    fake_extraction = json.dumps({
        "full_name": "Jane Doe", "linkedin_url": None, "current_title": "Senior Engineer",
        "connection_context_guess": None, "education": [], "experience": [],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)
    monkeypatch.setattr(apollo, "find_email", lambda full_name, company_name: None)
    client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
    )

    confirm = client.post(
        "/screenshots/1/confirm",
        data={
            "target_type": "alum",
            "full_name": "Jane Doe",
            "linkedin_url": "",
            "current_title": "Senior Engineer",
            "connection_context": "",
        },
        follow_redirects=False,
    )
    assert confirm.status_code == 303

    alum_detail = client.get("/alumni/1")
    assert "Jane Doe" in alum_detail.text


def test_confirm_review_persists_education_and_experience_for_new_alum(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    fake_extraction = json.dumps({
        "full_name": "Jane Doe", "linkedin_url": None, "current_title": "Senior Engineer",
        "connection_context_guess": None,
        "education": [{"school": "MIT", "degree": "BS CS", "grad_year": 2015}],
        "experience": [{"company_name": "Acme Corp", "title": "Engineer", "start_date": "2015-06", "end_date": None}],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)
    client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
    )

    confirm = client.post(
        "/screenshots/1/confirm",
        data={
            "target_type": "alum",
            "full_name": "Jane Doe",
            "linkedin_url": "",
            "current_title": "Senior Engineer",
            "connection_context": "",
        },
        follow_redirects=False,
    )
    assert confirm.status_code == 303

    alum_detail = client.get("/alumni/1")
    assert "MIT" in alum_detail.text
    assert "Acme Corp" in alum_detail.text

    from app.alumni import get_alum
    alum = get_alum(conn, 1)
    assert len(alum["education"]) == 1
    assert alum["education"][0]["school"] == "MIT"
    assert len(alum["experience"]) == 1
    assert alum["experience"][0]["company_name"] == "Acme Corp"


def test_company_screenshot_upload_review_confirm_updates_company(client, conn, monkeypatch):
    company_id = create_company(conn, "Beta Inc", "target")
    fake_extraction = json.dumps({
        "name": "Beta Inc",
        "industry": "Fintech",
        "notes": "Fast growing startup",
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)

    upload = client.post(
        "/screenshots/upload",
        data={"target_type": "company", "company_id": str(company_id)},
        files={"file": ("company.png", b"fake-bytes", "image/png")},
        follow_redirects=False,
    )
    assert upload.status_code == 303
    assert upload.headers["location"] == "/screenshots/1/review?target_type=company"

    review = client.get("/screenshots/1/review?target_type=company")
    assert review.status_code == 200
    assert "Fintech" in review.text
    assert 'name="industry"' in review.text

    confirm = client.post(
        "/screenshots/1/confirm",
        data={"target_type": "company", "name": "Beta Inc", "industry": "Fintech", "notes": "Fast growing startup"},
        follow_redirects=False,
    )
    assert confirm.status_code == 303
    assert confirm.headers["location"] == f"/companies/{company_id}"

    from app.companies import get_company
    company = get_company(conn, company_id)
    assert company["industry"] == "Fintech"
    assert company["notes"] == "Fast growing startup"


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


def test_review_detects_duplicate_and_shows_warning(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    from app.alumni import create_alum
    create_alum(conn, company_id, "Jane Doe", current_title="Existing Title")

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

    review = client.get("/screenshots/1/review?target_type=alum")
    assert review.status_code == 200
    assert "Possible duplicate" in review.text
    assert "Jane Doe" in review.text
    assert 'name="duplicate_action"' in review.text


def test_confirm_merge_duplicate_reuses_existing_alum(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    from app.alumni import create_alum, get_alum
    existing_id = create_alum(conn, company_id, "Jane Doe", current_title="Existing Title")

    fake_extraction = json.dumps({
        "full_name": "Jane Doe", "linkedin_url": None, "current_title": "Senior Engineer",
        "connection_context_guess": None,
        "education": [{"school": "MIT", "degree": "BS", "grad_year": 2015}],
        "experience": [],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)
    client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
    )

    confirm = client.post(
        "/screenshots/1/confirm",
        data={
            "target_type": "alum",
            "full_name": "Jane Doe",
            "linkedin_url": "",
            "current_title": "Senior Engineer",
            "connection_context": "",
            "duplicate_action": "merge",
        },
        follow_redirects=False,
    )
    assert confirm.status_code == 303
    assert confirm.headers["location"] == f"/alumni/{existing_id}"

    # No new education added to existing alum, and no second alum created.
    alum = get_alum(conn, existing_id)
    assert len(alum["education"]) == 0
    all_alumni = conn.execute("SELECT COUNT(*) AS c FROM alumni").fetchone()
    assert all_alumni["c"] == 1


def test_confirm_separate_creates_distinct_alum_with_own_details(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    from app.alumni import create_alum, get_alum
    existing_id = create_alum(conn, company_id, "Jane Doe", current_title="Existing Title")

    fake_extraction = json.dumps({
        "full_name": "Jane Doe", "linkedin_url": None, "current_title": "Senior Engineer",
        "connection_context_guess": None,
        "education": [{"school": "MIT", "degree": "BS", "grad_year": 2015}],
        "experience": [{"company_name": "Acme Corp", "title": "Engineer", "start_date": "2020", "end_date": None}],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)
    client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
    )

    confirm = client.post(
        "/screenshots/1/confirm",
        data={
            "target_type": "alum",
            "full_name": "Jane Doe",
            "linkedin_url": "",
            "current_title": "Senior Engineer",
            "connection_context": "",
            "duplicate_action": "separate",
        },
        follow_redirects=False,
    )
    assert confirm.status_code == 303
    new_alum_id = int(confirm.headers["location"].rsplit("/", 1)[-1])
    assert new_alum_id != existing_id

    all_alumni = conn.execute("SELECT COUNT(*) AS c FROM alumni").fetchone()
    assert all_alumni["c"] == 2

    new_alum = get_alum(conn, new_alum_id)
    assert len(new_alum["education"]) == 1
    assert new_alum["education"][0]["school"] == "MIT"
    assert len(new_alum["experience"]) == 1

    screenshot_row = conn.execute("SELECT alum_id FROM screenshots WHERE id = 1").fetchone()
    assert screenshot_row["alum_id"] == new_alum_id


def test_upload_sanitizes_path_traversal_filename(client, conn, monkeypatch, tmp_path):
    company_id = create_company(conn, "Acme Corp", "target")
    fake_extraction = json.dumps({
        "full_name": "Jane Doe", "linkedin_url": None, "current_title": None,
        "connection_context_guess": None, "education": [], "experience": [],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)

    response = client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("../../evil.png", b"fake-bytes", "image/png")},
        follow_redirects=False,
    )
    assert response.status_code == 303

    screenshots_dir = tmp_path / "screenshots"
    saved_files = list(screenshots_dir.iterdir())
    assert len(saved_files) == 1
    assert saved_files[0].name.endswith("-evil.png")
    # Ensure nothing escaped the screenshots directory.
    assert not (tmp_path / "evil.png").exists()
