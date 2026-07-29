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
    assert upload.headers["location"].startswith("/screenshots/1/review")

    # 3. Review shows extracted fields
    review = client.get("/screenshots/1/review?target_type=alum")
    assert "Jane Doe" in review.text
    assert "Senior Engineer" in review.text

    # 4. Confirm commits to the database
    confirm = client.post(
        "/screenshots/1/confirm",
        data={
            "target_type": "alum",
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

    # 5b. Persisted education/experience appear on the alum detail page (Task 9 fix)
    alum_detail = client.get("/alumni/1")
    assert "State University" in alum_detail.text
    assert "Prior Co" in alum_detail.text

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
            "target_type": "alum",
            "full_name": "Jane Doe",
            "linkedin_url": "https://linkedin.com/in/janedoe",
            "current_title": "Senior Engineer",
            "connection_context": "Alumni group",
        },
        follow_redirects=False,
    )
    assert second_confirm.headers["location"] == "/alumni/1"  # same alum, not a new id

    # 6b. Duplicate confirm did not re-add education/experience rows
    alum_detail_after_dup = client.get("/alumni/1")
    assert alum_detail_after_dup.text.count("State University") == 1
    assert alum_detail_after_dup.text.count("Prior Co") == 1
