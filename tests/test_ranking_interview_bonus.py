import pytest
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app.alumni import create_alum
from app import status, ranking


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


def test_interview_status_adds_bonus_to_weighted_score(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    conn.execute(
        "UPDATE companies SET fit_score=0.5, stability_score=0.5, growth_score=0.5, brand_equity_score=0.5 WHERE id=?",
        (company_id,),
    )
    conn.commit()
    alum_id = create_alum(conn, company_id, "Jane Doe")
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "interview")

    ranked = ranking.get_ranked_companies(conn)
    company = next(c for c in ranked if c["id"] == company_id)
    assert company["has_interview"] is True
    assert abs(company["weighted_score"] - min(1.0, 0.5 + ranking.INTERVIEW_BONUS)) < 0.0001


def test_no_interview_status_no_bonus(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    conn.execute(
        "UPDATE companies SET fit_score=0.5, stability_score=0.5, growth_score=0.5, brand_equity_score=0.5 WHERE id=?",
        (company_id,),
    )
    conn.commit()
    alum_id = create_alum(conn, company_id, "Jane Doe")
    status.update_status(conn, alum_id, "sent")

    ranked = ranking.get_ranked_companies(conn)
    company = next(c for c in ranked if c["id"] == company_id)
    assert company["has_interview"] is False
    assert abs(company["weighted_score"] - 0.5) < 0.0001


def test_interview_bonus_capped_at_one(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    conn.execute(
        "UPDATE companies SET fit_score=0.95, stability_score=0.95, growth_score=0.95, brand_equity_score=0.95 WHERE id=?",
        (company_id,),
    )
    conn.commit()
    alum_id = create_alum(conn, company_id, "Jane Doe")
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "interview")

    ranked = ranking.get_ranked_companies(conn)
    company = next(c for c in ranked if c["id"] == company_id)
    assert company["weighted_score"] <= 1.0


def test_interview_status_with_no_scores_stays_unscored(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    alum_id = create_alum(conn, company_id, "Jane Doe")
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "interview")

    ranked = ranking.get_ranked_companies(conn)
    company = next(c for c in ranked if c["id"] == company_id)
    assert company["has_interview"] is True
    assert company["weighted_score"] is None
