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


def test_webhook_malformed_json_body_is_noop_200(client):
    response = client.post(
        "/webhooks/reply-detected",
        content=b"not json at all {{{",
        headers={
            "Authorization": "Bearer test-secret-123",
            "Content-Type": "application/json",
        },
    )
    assert response.status_code == 200


def test_webhook_non_string_from_email_is_noop_200(client, conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    response = client.post(
        "/webhooks/reply-detected",
        json={"from_email": ["jane@example.com"]},
        headers={"Authorization": "Bearer test-secret-123"},
    )
    assert response.status_code == 200
    assert status.get_status(conn, alum_id)["status"] == "sent"


def test_webhook_case_mismatched_email_still_matches(client, conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    response = client.post(
        "/webhooks/reply-detected",
        json={"from_email": "JANE@EXAMPLE.COM"},
        headers={"Authorization": "Bearer test-secret-123"},
    )
    assert response.status_code == 200
    assert status.get_status(conn, alum_id)["status"] == "replied"
