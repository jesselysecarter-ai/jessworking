import json
import pytest
from fastapi.testclient import TestClient
from app.main import app, get_db
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app import scoring
from app import ranking as ranking_module


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


@pytest.fixture
def client(conn, monkeypatch):
    def override_get_db():
        yield conn

    def _guard(*args, **kwargs):
        raise RuntimeError(
            "live Claude call attempted in test — no test should reach this without its own monkeypatch"
        )

    monkeypatch.setattr(scoring, "_call_claude_research", _guard)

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
    assert page.status_code == 200


def test_post_rankings_weights_rejects_negative(client, conn):
    before = ranking_module.get_weights(conn)

    response = client.post(
        "/rankings/weights",
        data={"weight_fit": "-0.1", "weight_stability_growth": "0.5", "weight_brand_equity": "0.5"},
        follow_redirects=False,
    )
    assert response.status_code == 400

    after = ranking_module.get_weights(conn)
    assert after == before


def test_post_rankings_weights_rejects_all_zero(client, conn):
    before = ranking_module.get_weights(conn)

    response = client.post(
        "/rankings/weights",
        data={"weight_fit": "0", "weight_stability_growth": "0", "weight_brand_equity": "0"},
        follow_redirects=False,
    )
    assert response.status_code == 400

    after = ranking_module.get_weights(conn)
    assert after == before


def test_changing_weights_resorts_rankings(client, conn):
    # Company A: strong fit, weak brand equity.
    a_id = create_company(conn, "Company A", "target")
    # Company B: weak fit, strong brand equity.
    b_id = create_company(conn, "Company B", "target")

    now = "2026-07-29T00:00:00+00:00"
    conn.execute(
        """
        UPDATE companies
        SET fit_score = 0.9, stability_score = 0.9, growth_score = 0.9,
            brand_equity_score = 0.1, scores_updated_at = ?
        WHERE id = ?
        """,
        (now, a_id),
    )
    conn.execute(
        """
        UPDATE companies
        SET fit_score = 0.1, stability_score = 0.1, growth_score = 0.1,
            brand_equity_score = 0.9, scores_updated_at = ?
        WHERE id = ?
        """,
        (now, b_id),
    )
    conn.commit()

    # Default weights are roughly equal, so higher fit_score (A) should lead
    # given fit and brand_equity are the differentiators.
    page = client.get("/rankings")
    assert page.status_code == 200
    a_pos = page.text.index("Company A")
    b_pos = page.text.index("Company B")
    assert a_pos < b_pos

    response = client.post(
        "/rankings/weights",
        data={"weight_fit": "0.0", "weight_stability_growth": "0.0", "weight_brand_equity": "1.0"},
        follow_redirects=False,
    )
    assert response.status_code == 303

    page = client.get("/rankings")
    assert page.status_code == 200
    a_pos = page.text.index("Company A")
    b_pos = page.text.index("Company B")
    assert b_pos < a_pos
