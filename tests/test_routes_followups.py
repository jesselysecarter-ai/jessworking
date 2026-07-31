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
