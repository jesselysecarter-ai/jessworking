import pytest
from app.db import get_connection, init_db, run_migrations
from app.companies import create_company
from app.alumni import create_alum, add_education, add_experience
from app.resume import save_resume
from app import outreach


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    run_migrations(c)
    yield c
    c.close()


@pytest.fixture
def alum_id(conn):
    company_id = create_company(conn, "Acme Corp", "target", industry="Software")
    alum_id = create_alum(
        conn, company_id, "Jane Doe",
        current_title="Senior Engineer", connection_context="Met at alumni mixer",
    )
    add_education(conn, alum_id, "State University", degree="BS CS", grad_year=2015)
    add_experience(conn, alum_id, "Prior Co", title="Junior Engineer")
    return alum_id


def test_create_and_list_drafts_newest_first(conn, alum_id):
    create_draft_id_1 = outreach.create_draft(conn, alum_id, None, "First draft text")
    create_draft_id_2 = outreach.create_draft(conn, alum_id, "be more casual", "Second draft text")

    drafts = outreach.list_drafts_for_alum(conn, alum_id)

    assert len(drafts) == 2
    assert create_draft_id_2 > create_draft_id_1
    assert drafts[0]["id"] == create_draft_id_2
    assert drafts[0]["draft_text"] == "Second draft text"
    assert drafts[0]["tone_note"] == "be more casual"
    assert drafts[1]["id"] == create_draft_id_1
    assert drafts[1]["draft_text"] == "First draft text"


def test_generate_draft_saves_and_returns_text(conn, alum_id, monkeypatch):
    monkeypatch.setattr(outreach, "_call_claude", lambda prompt: "Generated outreach message.")

    result = outreach.generate_draft(conn, alum_id)

    assert result == "Generated outreach message."
    drafts = outreach.list_drafts_for_alum(conn, alum_id)
    assert len(drafts) == 1
    assert drafts[0]["draft_text"] == "Generated outreach message."


def test_generate_draft_prompt_includes_alum_and_company_context(conn, alum_id, monkeypatch):
    captured = {}

    def fake_call(prompt):
        captured["prompt"] = prompt
        return "some draft"

    monkeypatch.setattr(outreach, "_call_claude", fake_call)
    outreach.generate_draft(conn, alum_id)

    assert "Jane Doe" in captured["prompt"]
    assert "Acme Corp" in captured["prompt"]
    assert "Senior Engineer" in captured["prompt"]


def test_generate_draft_includes_resume_when_present(conn, alum_id, monkeypatch):
    save_resume(conn, "10 years of Python experience")
    captured = {}

    def fake_call(prompt):
        captured["prompt"] = prompt
        return "some draft"

    monkeypatch.setattr(outreach, "_call_claude", fake_call)
    outreach.generate_draft(conn, alum_id)

    assert "10 years of Python experience" in captured["prompt"]


def test_generate_draft_works_without_resume(conn, alum_id, monkeypatch):
    monkeypatch.setattr(outreach, "_call_claude", lambda prompt: "some draft")
    result = outreach.generate_draft(conn, alum_id)  # must not raise
    assert result == "some draft"


def test_generate_draft_includes_tone_note_when_provided(conn, alum_id, monkeypatch):
    captured = {}

    def fake_call(prompt):
        captured["prompt"] = prompt
        return "some draft"

    monkeypatch.setattr(outreach, "_call_claude", fake_call)
    outreach.generate_draft(conn, alum_id, tone_note="mention their career switch")

    assert "mention their career switch" in captured["prompt"]


def test_generate_draft_propagates_call_failure(conn, alum_id, monkeypatch):
    def failing_call(prompt):
        raise RuntimeError("simulated API failure")

    monkeypatch.setattr(outreach, "_call_claude", failing_call)

    with pytest.raises(RuntimeError):
        outreach.generate_draft(conn, alum_id)

    # no draft row should have been created on failure
    assert outreach.list_drafts_for_alum(conn, alum_id) == []


def test_generate_draft_raises_value_error_for_nonexistent_alum(conn):
    with pytest.raises(ValueError):
        outreach.generate_draft(conn, 99999)
