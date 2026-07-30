from datetime import datetime, timedelta, timezone
import pytest
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app.alumni import create_alum, update_email, find_alum_by_email
from app import status


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


@pytest.fixture
def alum_id(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    return create_alum(conn, company_id, "Jane Doe")


def test_update_and_find_alum_by_email(conn, alum_id):
    update_email(conn, alum_id, "jane@example.com")
    found = find_alum_by_email(conn, "jane@example.com")
    assert found["id"] == alum_id


def test_find_alum_by_email_no_match_returns_none(conn):
    assert find_alum_by_email(conn, "nobody@example.com") is None


def test_email_matching_is_case_insensitive(conn, alum_id):
    update_email(conn, alum_id, "Jane@Example.com")
    found = find_alum_by_email(conn, "jane@example.com")
    assert found is not None
    assert found["id"] == alum_id
    # Also normalized on the way in
    assert found["email"] == "jane@example.com"


def test_get_status_defaults_to_not_sent(conn, alum_id):
    result = status.get_status(conn, alum_id)
    assert result["status"] == "not_sent"
    assert result["sent_at"] is None


def test_update_status_not_sent_to_sent(conn, alum_id):
    result = status.update_status(conn, alum_id, "sent")
    assert result["status"] == "sent"
    assert result["sent_at"] is not None


def test_update_status_sent_to_replied(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    result = status.update_status(conn, alum_id, "replied")
    assert result["status"] == "replied"
    assert result["replied_at"] is not None


def test_update_status_sent_to_interview_directly(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    result = status.update_status(conn, alum_id, "interview")
    assert result["status"] == "interview"


def test_update_status_replied_to_interview(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "replied")
    result = status.update_status(conn, alum_id, "interview")
    assert result["status"] == "interview"


def test_update_status_rejects_skipping_from_not_sent_to_replied(conn, alum_id):
    with pytest.raises(ValueError):
        status.update_status(conn, alum_id, "replied")


def test_update_status_rejects_backward_transition(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "replied")
    with pytest.raises(ValueError):
        status.update_status(conn, alum_id, "sent")


def test_update_status_rejects_transition_from_interview(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "interview")
    with pytest.raises(ValueError):
        status.update_status(conn, alum_id, "replied")


def test_list_followups_includes_stale_sent(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    conn.execute("UPDATE outreach_status SET sent_at = ? WHERE alum_id = ?", (old, alum_id))
    conn.commit()

    followups = status.list_followups(conn)
    assert len(followups) == 1
    assert followups[0]["alum_id"] == alum_id


def test_list_followups_excludes_recent_sent(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    recent = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    conn.execute("UPDATE outreach_status SET sent_at = ? WHERE alum_id = ?", (recent, alum_id))
    conn.commit()

    assert status.list_followups(conn) == []


def test_list_followups_excludes_already_replied(conn, alum_id):
    status.update_status(conn, alum_id, "sent")
    status.update_status(conn, alum_id, "replied")
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    conn.execute("UPDATE outreach_status SET sent_at = ? WHERE alum_id = ?", (old, alum_id))
    conn.commit()

    assert status.list_followups(conn) == []


def test_list_company_ids_with_interview_status(conn):
    company_a = create_company(conn, "InterviewCo", "target")
    company_b = create_company(conn, "NoInterviewCo", "target")
    alum_a = create_alum(conn, company_a, "Alum A")
    alum_b = create_alum(conn, company_b, "Alum B")
    status.update_status(conn, alum_a, "sent")
    status.update_status(conn, alum_a, "interview")
    status.update_status(conn, alum_b, "sent")

    result = status.list_company_ids_with_interview_status(conn)
    assert result == {company_a}
