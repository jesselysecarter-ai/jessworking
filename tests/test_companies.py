import pytest
from app.db import get_connection, init_db
from app.companies import (
    create_company,
    get_company,
    list_companies,
    find_company_by_name,
    update_company_scores,
)


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


def test_create_and_get_company(conn):
    company_id = create_company(conn, "Acme Corp", "target", industry="Software")
    company = get_company(conn, company_id)
    assert company["name"] == "Acme Corp"
    assert company["status"] == "target"
    assert company["industry"] == "Software"


def test_list_companies_returns_all(conn):
    create_company(conn, "Acme Corp", "target")
    create_company(conn, "Globex", "prospect")
    companies = list_companies(conn)
    assert {c["name"] for c in companies} == {"Acme Corp", "Globex"}


def test_find_company_by_name_case_insensitive(conn):
    create_company(conn, "Acme Corp", "target")
    found = find_company_by_name(conn, "acme corp")
    assert found is not None
    assert found["name"] == "Acme Corp"


def test_find_company_by_name_no_match_returns_none(conn):
    assert find_company_by_name(conn, "Nonexistent") is None


def test_update_company_scores(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    update_company_scores(conn, company_id, stability_score=0.8, growth_score=0.6)
    company = get_company(conn, company_id)
    assert company["stability_score"] == 0.8
    assert company["growth_score"] == 0.6
    assert company["brand_equity_score"] is None
