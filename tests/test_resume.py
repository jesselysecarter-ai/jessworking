import pytest
from app.db import get_connection, init_db, run_migrations
from app.resume import get_resume, save_resume


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


def test_get_resume_returns_none_when_not_saved(conn):
    assert get_resume(conn) is None


def test_save_and_get_resume(conn):
    save_resume(conn, "Experienced software engineer...")
    resume = get_resume(conn)
    assert resume["raw_text"] == "Experienced software engineer..."


def test_save_resume_overwrites_previous(conn):
    save_resume(conn, "First version")
    save_resume(conn, "Second version")
    resume = get_resume(conn)
    assert resume["raw_text"] == "Second version"
