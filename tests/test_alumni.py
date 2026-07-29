import pytest
from app.db import get_connection, init_db
from app.companies import create_company
from app.alumni import create_alum, add_education, add_experience, get_alum, list_alumni


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def company_id(conn):
    return create_company(conn, "Acme Corp", "target")


def test_create_and_get_alum(conn, company_id):
    alum_id = create_alum(
        conn,
        company_id,
        "Jane Doe",
        linkedin_url="https://linkedin.com/in/janedoe",
        current_title="Senior Engineer",
        connection_context="Met at alumni mixer",
    )
    alum = get_alum(conn, alum_id)
    assert alum["full_name"] == "Jane Doe"
    assert alum["company_id"] == company_id
    assert alum["education"] == []
    assert alum["experience"] == []


def test_alum_includes_education_and_experience(conn, company_id):
    alum_id = create_alum(conn, company_id, "Jane Doe")
    add_education(conn, alum_id, "State University", degree="BS Computer Science", grad_year=2015)
    add_experience(conn, alum_id, "Prior Co", title="Junior Engineer", start_date="2015-06", end_date="2018-01")

    alum = get_alum(conn, alum_id)
    assert len(alum["education"]) == 1
    assert alum["education"][0]["school"] == "State University"
    assert len(alum["experience"]) == 1
    assert alum["experience"][0]["company_name"] == "Prior Co"


def test_list_alumni_filters_by_company_id(conn):
    company_a = create_company(conn, "Acme Corp", "target")
    company_b = create_company(conn, "Globex", "target")
    create_alum(conn, company_a, "Jane Doe")
    create_alum(conn, company_b, "John Smith")

    acme_alumni = list_alumni(conn, company_id=company_a)
    assert [a["full_name"] for a in acme_alumni] == ["Jane Doe"]

    all_alumni = list_alumni(conn)
    assert len(all_alumni) == 2
