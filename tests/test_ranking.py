from datetime import datetime, timedelta, timezone
import pytest
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app import ranking


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


def test_is_stale_true_for_none():
    assert ranking.is_stale(None) is True


def test_is_stale_true_for_old_timestamp():
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    assert ranking.is_stale(old) is True


def test_is_stale_false_for_recent_timestamp():
    recent = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    assert ranking.is_stale(recent) is False


def test_get_weights_returns_defaults(conn):
    weights = ranking.get_weights(conn)
    assert abs(weights["weight_fit"] - 0.3333) < 0.0001


def test_update_and_get_weights(conn):
    ranking.update_weights(conn, 0.5, 0.3, 0.2)
    weights = ranking.get_weights(conn)
    assert weights["weight_fit"] == 0.5
    assert weights["weight_stability_growth"] == 0.3
    assert weights["weight_brand_equity"] == 0.2


def test_compute_weighted_score_all_present():
    weights = {"weight_fit": 1, "weight_stability_growth": 1, "weight_brand_equity": 1}
    score = ranking.compute_weighted_score(
        fit_score=0.9, stability_score=0.6, growth_score=0.4, brand_equity_score=0.5,
        weights=weights,
    )
    # normalized weights are 1/3 each; stability_growth avg = 0.5
    expected = (1 / 3) * 0.9 + (1 / 3) * 0.5 + (1 / 3) * 0.5
    assert abs(score - expected) < 0.0001


def test_compute_weighted_score_all_none_returns_none():
    weights = {"weight_fit": 1, "weight_stability_growth": 1, "weight_brand_equity": 1}
    score = ranking.compute_weighted_score(
        fit_score=None, stability_score=None, growth_score=None, brand_equity_score=None,
        weights=weights,
    )
    assert score is None


def test_compute_weighted_score_partial_treats_missing_as_zero():
    weights = {"weight_fit": 1, "weight_stability_growth": 0, "weight_brand_equity": 0}
    score = ranking.compute_weighted_score(
        fit_score=0.9, stability_score=None, growth_score=None, brand_equity_score=None,
        weights=weights,
    )
    assert abs(score - 0.9) < 0.0001


def test_get_ranked_companies_sorts_descending_and_unscored_last(conn):
    high = create_company(conn, "HighScorer", "target")
    low = create_company(conn, "LowScorer", "target")
    unscored = create_company(conn, "Unscored", "target")

    conn.execute(
        "UPDATE companies SET fit_score=0.9, stability_score=0.9, growth_score=0.9, brand_equity_score=0.9 WHERE id=?",
        (high,),
    )
    conn.execute(
        "UPDATE companies SET fit_score=0.1, stability_score=0.1, growth_score=0.1, brand_equity_score=0.1 WHERE id=?",
        (low,),
    )
    conn.commit()

    ranked = ranking.get_ranked_companies(conn)
    names_in_order = [c["name"] for c in ranked]
    assert names_in_order == ["HighScorer", "LowScorer", "Unscored"]
    assert ranked[0]["weighted_score"] > ranked[1]["weighted_score"]
    assert ranked[2]["weighted_score"] is None
