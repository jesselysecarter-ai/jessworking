import sqlite3
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_resume(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute("SELECT * FROM resume WHERE id = 1").fetchone()
    return dict(row) if row else None


def save_resume(conn: sqlite3.Connection, raw_text: str) -> None:
    conn.execute(
        """
        INSERT INTO resume (id, raw_text, updated_at) VALUES (1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET raw_text = excluded.raw_text, updated_at = excluded.updated_at
        """,
        (raw_text, _now()),
    )
    conn.commit()
