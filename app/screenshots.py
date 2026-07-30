import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_screenshot_file(file_bytes: bytes, original_filename: str) -> str:
    directory = os.environ.get("SCREENSHOT_DIR", "./data/screenshots")
    Path(directory).mkdir(parents=True, exist_ok=True)
    safe_original = os.path.basename(original_filename or "upload")
    safe_name = f"{uuid.uuid4()}-{safe_original}"
    path = str(Path(directory) / safe_name)
    with open(path, "wb") as f:
        f.write(file_bytes)
    return path


def create_screenshot_record(
    conn: sqlite3.Connection,
    file_path: str,
    alum_id: int | None = None,
    company_id: int | None = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO screenshots (alum_id, company_id, file_path, uploaded_at, extraction_status)
        VALUES (?, ?, ?, ?, 'pending')
        """,
        (alum_id, company_id, file_path, _now()),
    )
    conn.commit()
    return cur.lastrowid


def update_screenshot_extraction(
    conn: sqlite3.Connection,
    screenshot_id: int,
    raw_extracted_json: str | None,
    status: str,
    error_message: str | None = None,
) -> None:
    conn.execute(
        """
        UPDATE screenshots
        SET raw_extracted_json = ?, extraction_status = ?, error_message = ?
        WHERE id = ?
        """,
        (raw_extracted_json, status, error_message, screenshot_id),
    )
    conn.commit()


def get_screenshot(conn: sqlite3.Connection, screenshot_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM screenshots WHERE id = ?", (screenshot_id,)
    ).fetchone()
    return dict(row) if row else None
