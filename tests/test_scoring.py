import json
import pytest
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company, get_company
from app.resume import save_resume
from app import scoring


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


@pytest.fixture
def company_id(conn):
    return create_company(conn, "Acme Corp", "target", industry="Software")


FAKE_RESEARCH_RESPONSE = json.dumps({
    "fit_score": 0.8,
    "fit_rationale": "Strong backend experience matches their stack.",
    "stability_score": 0.7,
    "stability_rationale": "Profitable for 5+ years.",
    "growth_score": 0.6,
    "growth_rationale": "Steady headcount growth.",
    "brand_equity_score": 0.9,
    "brand_equity_rationale": "Well-known in the industry.",
})


def test_score_company_writes_scores_to_company_row(conn, company_id, monkeypatch):
    monkeypatch.setattr(
        scoring, "_call_claude_research",
        lambda company_name, industry, notes, resume_text: FAKE_RESEARCH_RESPONSE,
    )

    result = scoring.score_company(conn, company_id)

    assert result["fit_score"] == 0.8
    company = get_company(conn, company_id)
    assert company["fit_score"] == 0.8
    assert company["stability_rationale"] == "Profitable for 5+ years."
    assert company["scores_updated_at"] is not None


def test_score_company_passes_resume_text_when_present(conn, company_id, monkeypatch):
    save_resume(conn, "10 years of Python experience")
    captured = {}

    def fake_call(company_name, industry, notes, resume_text):
        captured["resume_text"] = resume_text
        return FAKE_RESEARCH_RESPONSE

    monkeypatch.setattr(scoring, "_call_claude_research", fake_call)
    scoring.score_company(conn, company_id)

    assert captured["resume_text"] == "10 years of Python experience"


def test_score_company_passes_none_resume_text_when_absent(conn, company_id, monkeypatch):
    captured = {}

    def fake_call(company_name, industry, notes, resume_text):
        captured["resume_text"] = resume_text
        return FAKE_RESEARCH_RESPONSE

    monkeypatch.setattr(scoring, "_call_claude_research", fake_call)
    scoring.score_company(conn, company_id)

    assert captured["resume_text"] is None


def test_score_company_raises_scoring_error_on_malformed_json(conn, company_id, monkeypatch):
    monkeypatch.setattr(
        scoring, "_call_claude_research",
        lambda company_name, industry, notes, resume_text: "not json",
    )

    with pytest.raises(scoring.ScoringError):
        scoring.score_company(conn, company_id)


def test_score_company_strips_markdown_code_fences(conn, company_id, monkeypatch):
    fenced_response = f"```json\n{FAKE_RESEARCH_RESPONSE}\n```"
    monkeypatch.setattr(
        scoring, "_call_claude_research",
        lambda company_name, industry, notes, resume_text: fenced_response,
    )

    result = scoring.score_company(conn, company_id)

    assert result["fit_score"] == 0.8
