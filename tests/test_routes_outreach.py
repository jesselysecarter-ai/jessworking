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


def test_draft_outreach_nonexistent_alum_returns_404(client, conn):
    response = client.post("/alumni/99999/draft-outreach", data={"tone_note": ""})
    assert response.status_code == 404


def test_draft_outreach_multiple_drafts_shown_newest_first(client, conn, alum_id, monkeypatch):
    monkeypatch.setattr(outreach, "_call_claude", lambda prompt: "First draft.")
    client.post(f"/alumni/{alum_id}/draft-outreach", data={"tone_note": ""})

    monkeypatch.setattr(outreach, "_call_claude", lambda prompt: "Second draft.")
    client.post(f"/alumni/{alum_id}/draft-outreach", data={"tone_note": ""})

    page = client.get(f"/alumni/{alum_id}")
    assert page.text.index("Second draft.") < page.text.index("First draft.")
