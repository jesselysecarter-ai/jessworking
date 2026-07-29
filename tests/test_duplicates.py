import pytest
from app.db import get_connection, init_db
from app.companies import create_company
from app.alumni import create_alum
from app.duplicates import find_duplicate_alum


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def company_id(conn):
    return create_company(conn, "Acme Corp", "target")


def test_exact_linkedin_url_match(conn, company_id):
    create_alum(conn, company_id, "Jane Doe", linkedin_url="https://linkedin.com/in/janedoe")
    dup = find_duplicate_alum(conn, "Jane D.", company_id, linkedin_url="https://linkedin.com/in/janedoe")
    assert dup is not None
    assert dup["full_name"] == "Jane Doe"


def test_fuzzy_name_match_within_same_company(conn, company_id):
    create_alum(conn, company_id, "Jane Doe")
    dup = find_duplicate_alum(conn, "Jane Doe", company_id, linkedin_url=None)
    assert dup is not None


def test_no_match_returns_none(conn, company_id):
    create_alum(conn, company_id, "Jane Doe")
    dup = find_duplicate_alum(conn, "Totally Different Person", company_id, linkedin_url=None)
    assert dup is None


def test_same_name_different_company_no_match(conn):
    company_a = create_company(conn, "Acme Corp", "target")
    company_b = create_company(conn, "Globex", "target")
    create_alum(conn, company_a, "Jane Doe")
    dup = find_duplicate_alum(conn, "Jane Doe", company_b, linkedin_url=None)
    assert dup is None
