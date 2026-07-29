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
