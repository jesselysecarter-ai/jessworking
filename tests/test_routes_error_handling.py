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


def test_missing_screenshot_returns_404(client):
    assert client.get("/screenshots/999/review").status_code == 404


def test_missing_alum_returns_404(client):
    assert client.get("/alumni/999").status_code == 404


def test_missing_company_returns_404(client):
    assert client.get("/companies/999").status_code == 404


def test_confirm_missing_full_name_returns_400(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    fake_extraction = json.dumps({
        "full_name": "Jane Doe", "linkedin_url": None, "current_title": None,
        "connection_context_guess": None, "education": [], "experience": [],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)
    client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
    )

    resp = client.post(
        "/screenshots/1/confirm",
        data={"target_type": "alum", "full_name": "   "},
    )
    assert resp.status_code == 400


def test_upload_generic_exception_lands_in_error_state_not_500(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")

    def boom(image_bytes, media_type, prompt):
        raise KeyError("ANTHROPIC_API_KEY")

    monkeypatch.setattr(extraction, "_call_claude", boom)

    resp = client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
        follow_redirects=False,
    )
    assert resp.status_code == 303

    from app.screenshots import get_screenshot
    screenshot = get_screenshot(conn, 1)
    assert screenshot["extraction_status"] == "error"
    assert screenshot["error_message"]


def test_retry_route_reattempts_extraction(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    monkeypatch.setattr(
        extraction, "_call_claude", lambda image_bytes, media_type, prompt: "not json"
    )
    client.post(
        "/screenshots/upload",
        data={"target_type": "alum", "company_id": str(company_id)},
        files={"file": ("profile.png", b"fake-bytes", "image/png")},
    )
    from app.screenshots import get_screenshot
    assert get_screenshot(conn, 1)["extraction_status"] == "error"

    fake_extraction = json.dumps({
        "full_name": "Jane Doe", "linkedin_url": None, "current_title": None,
        "connection_context_guess": None, "education": [], "experience": [],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)

    resp = client.post(
        "/screenshots/1/retry",
        data={"target_type": "alum"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert get_screenshot(conn, 1)["extraction_status"] == "parsed"


def test_reload_review_without_target_type_query_param_uses_stored_value(client, conn, monkeypatch):
    company_id = create_company(conn, "Acme Corp", "target")
    fake_extraction = json.dumps({
        "name": "Beta Inc", "industry": "Fintech", "notes": None,
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_extraction)
    client.post(
        "/screenshots/upload",
        data={"target_type": "company", "company_id": str(company_id)},
        files={"file": ("company.png", b"fake-bytes", "image/png")},
    )

    # No ?target_type= query param this time.
    review = client.get("/screenshots/1/review")
    assert 'name="industry"' in review.text
