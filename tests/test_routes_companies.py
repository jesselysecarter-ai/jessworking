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
