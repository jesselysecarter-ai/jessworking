import base64

import pytest
from fastapi.testclient import TestClient

from app.main import app, get_db
from app.db import get_connection, init_db, run_migrations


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


def _basic_header(username, password):
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def test_no_credentials_rejected_when_env_set(client, monkeypatch):
    monkeypatch.setenv("APP_USERNAME", "alice")
    monkeypatch.setenv("APP_PASSWORD", "s3cret")
    response = client.get("/companies")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Basic"


def test_correct_credentials_succeed_when_env_set(client, monkeypatch):
    monkeypatch.setenv("APP_USERNAME", "alice")
    monkeypatch.setenv("APP_PASSWORD", "s3cret")
    response = client.get("/companies", headers=_basic_header("alice", "s3cret"))
    assert response.status_code == 200


def test_wrong_credentials_rejected_when_env_set(client, monkeypatch):
    monkeypatch.setenv("APP_USERNAME", "alice")
    monkeypatch.setenv("APP_PASSWORD", "s3cret")
    response = client.get("/companies", headers=_basic_header("alice", "wrong"))
    assert response.status_code == 401


def test_health_reachable_without_credentials_when_env_set(client, monkeypatch):
    monkeypatch.setenv("APP_USERNAME", "alice")
    monkeypatch.setenv("APP_PASSWORD", "s3cret")
    response = client.get("/health")
    assert response.status_code == 200


def test_health_reachable_without_credentials_when_env_unset(client, monkeypatch):
    monkeypatch.delenv("APP_USERNAME", raising=False)
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    response = client.get("/health")
    assert response.status_code == 200


def test_webhook_not_protected_by_basic_auth_still_requires_bearer_token(client, monkeypatch):
    monkeypatch.setenv("APP_USERNAME", "alice")
    monkeypatch.setenv("APP_PASSWORD", "s3cret")
    monkeypatch.setenv("WEBHOOK_SECRET", "test-secret-123")
    # Correct Basic Auth creds supplied, but no bearer token -> must still 401
    # via the webhook's own auth check, not succeed via Basic Auth.
    response = client.post(
        "/webhooks/reply-detected",
        json={"from_email": "jane@example.com"},
        headers=_basic_header("alice", "s3cret"),
    )
    assert response.status_code == 401


def test_companies_reachable_without_credentials_when_env_unset(client, monkeypatch):
    monkeypatch.delenv("APP_USERNAME", raising=False)
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    response = client.get("/companies")
    assert response.status_code == 200


def test_only_username_set_rejects_even_without_credentials(client, monkeypatch):
    monkeypatch.setenv("APP_USERNAME", "alice")
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    response = client.get("/companies")
    assert response.status_code == 401


def test_only_password_set_rejects_even_without_credentials(client, monkeypatch):
    monkeypatch.delenv("APP_USERNAME", raising=False)
    monkeypatch.setenv("APP_PASSWORD", "s3cret")
    response = client.get("/companies")
    assert response.status_code == 401
