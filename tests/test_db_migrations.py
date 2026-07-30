import pytest
from app.db import get_connection, init_db, run_migrations


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


def test_run_migrations_adds_score_columns_to_companies(conn):
    run_migrations(conn)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(companies)")}
    assert {
        "fit_score",
        "fit_rationale",
        "stability_rationale",
        "growth_rationale",
        "brand_equity_rationale",
        "scores_updated_at",
    }.issubset(columns)


def test_run_migrations_is_idempotent(conn):
    run_migrations(conn)
    run_migrations(conn)  # must not raise
    columns = [row["name"] for row in conn.execute("PRAGMA table_info(companies)")]
    assert columns.count("fit_score") == 1


def test_run_migrations_creates_default_ranking_weights_row(conn):
    run_migrations(conn)
    row = conn.execute("SELECT * FROM ranking_weights WHERE id = 1").fetchone()
    assert row is not None
    assert abs(row["weight_fit"] - 0.3333) < 0.0001


def test_init_db_creates_resume_and_ranking_weights_tables(conn):
    tables = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"resume", "ranking_weights"}.issubset(tables)
