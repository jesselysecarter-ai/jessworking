import os
import pytest
from app.db import get_connection, init_db
from app.companies import create_company
from app.screenshots import (
    save_screenshot_file,
    create_screenshot_record,
    update_screenshot_extraction,
    get_screenshot,
)


@pytest.fixture
def conn(tmp_path):
    c = get_connection(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


@pytest.fixture(autouse=True)
def screenshot_dir(tmp_path, monkeypatch):
    d = tmp_path / "screenshots"
    monkeypatch.setenv("SCREENSHOT_DIR", str(d))
    return d


def test_save_screenshot_file_writes_to_disk(screenshot_dir):
    path = save_screenshot_file(b"fake-image-bytes", "profile.png")
    assert os.path.exists(path)
    with open(path, "rb") as f:
        assert f.read() == b"fake-image-bytes"


def test_create_and_get_screenshot_record_defaults_to_pending(conn):
    company_id = create_company(conn, "Acme Corp", "target")
    screenshot_id = create_screenshot_record(conn, "/tmp/fake.png", company_id=company_id)
    record = get_screenshot(conn, screenshot_id)
    assert record["extraction_status"] == "pending"
    assert record["company_id"] == company_id
    assert record["alum_id"] is None


def test_update_screenshot_extraction_to_parsed(conn):
    screenshot_id = create_screenshot_record(conn, "/tmp/fake.png")
    update_screenshot_extraction(conn, screenshot_id, raw_extracted_json='{"full_name": "Jane"}', status="parsed")
    record = get_screenshot(conn, screenshot_id)
    assert record["extraction_status"] == "parsed"
    assert record["raw_extracted_json"] == '{"full_name": "Jane"}'


def test_update_screenshot_extraction_to_error(conn):
    screenshot_id = create_screenshot_record(conn, "/tmp/fake.png")
    update_screenshot_extraction(conn, screenshot_id, raw_extracted_json=None, status="error", error_message="API timeout")
    record = get_screenshot(conn, screenshot_id)
    assert record["extraction_status"] == "error"
    assert record["error_message"] == "API timeout"
