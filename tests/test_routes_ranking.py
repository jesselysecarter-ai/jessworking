import json
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app import scoring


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


def test_get_resume_empty(client):
    response = client.get("/resume")
    assert response.status_code == 200


def test_post_resume_saves_and_redisplays(client):
    response = client.post("/resume", data={"raw_text": "My resume text"}, follow_redirects=False)
    assert response.status_code == 303

    page = client.get("/resume")
    assert "My resume text" in page.text


FAKE_RESEARCH_RESPONSE = json.dumps({
    "fit_score": 0.8, "fit_rationale": "Good fit.",
    "stability_score": 0.7, "stability_rationale": "Stable.",
    "growth_score": 0.6, "growth_rationale": "Growing.",
    "brand_equity_score": 0.9, "brand_equity_rationale": "Well known.",
})


def test_rankings_scores_unscored_companies_and_renders(client, conn, monkeypatch):
    create_company(conn, "Acme Corp", "target")
    monkeypatch.setattr(
        scoring, "_call_claude_research",
        lambda company_name, industry, notes, resume_text: FAKE_RESEARCH_RESPONSE,
    )

    response = client.get("/rankings")

    assert response.status_code == 200
    assert "Acme Corp" in response.text
    assert "0.8" in response.text or "0.800" in response.text


def test_rankings_survives_one_company_scoring_failure(client, conn, monkeypatch):
    create_company(conn, "GoodCo", "target")
    create_company(conn, "BadCo", "target")

    def flaky(company_name, industry, notes, resume_text):
        if company_name == "BadCo":
            raise RuntimeError("simulated API failure")
        return FAKE_RESEARCH_RESPONSE

    monkeypatch.setattr(scoring, "_call_claude_research", flaky)

    response = client.get("/rankings")

    assert response.status_code == 200
    assert "GoodCo" in response.text
    assert "BadCo" in response.text
    assert "Failed to score BadCo" in response.text


def test_post_rankings_weights_updates_and_redirects(client):
    response = client.post(
        "/rankings/weights",
        data={"weight_fit": "0.5", "weight_stability_growth": "0.3", "weight_brand_equity": "0.2"},
        follow_redirects=False,
    )
    assert response.status_code == 303

    page = client.get("/rankings")
    assert response.status_code in (200, 303)
