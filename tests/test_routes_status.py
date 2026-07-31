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
