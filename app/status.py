import sqlite3
from datetime import datetime, timedelta, timezone

FOLLOWUP_THRESHOLD_DAYS = 7

VALID_TRANSITIONS: dict[str, set[str]] = {
    "not_sent": {"sent"},
    "sent": {"replied", "interview"},
    "replied": {"interview"},
    "interview": set(),
}

_TIMESTAMP_COLUMN = {
    "sent": "sent_at",
    "replied": "replied_at",
    "interview": "interview_at",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_status(conn: sqlite3.Connection, alum_id: int) -> dict:
    row = conn.execute(
        "SELECT * FROM outreach_status WHERE alum_id = ?", (alum_id,)
    ).fetchone()
    if row:
        return dict(row)
    return {
        "alum_id": alum_id,
        "status": "not_sent",
        "sent_at": None,
        "replied_at": None,
        "interview_at": None,
        "updated_at": None,
    }


def update_status(conn: sqlite3.Connection, alum_id: int, new_status: str) -> dict:
    current = get_status(conn, alum_id)
    if new_status not in VALID_TRANSITIONS.get(current["status"], set()):
        raise ValueError(
            f"Cannot transition alum {alum_id} from {current['status']!r} to {new_status!r}"
        )

    now = _now()
    timestamp_column = _TIMESTAMP_COLUMN[new_status]
    conn.execute(
        f"""
        INSERT INTO outreach_status (alum_id, status, {timestamp_column}, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(alum_id) DO UPDATE SET
            status = excluded.status,
            {timestamp_column} = excluded.{timestamp_column},
            updated_at = excluded.updated_at
        """,
        (alum_id, new_status, now, now),
    )
    conn.commit()
    return get_status(conn, alum_id)


def list_followups(conn: sqlite3.Connection) -> list[dict]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=FOLLOWUP_THRESHOLD_DAYS)).isoformat()
    rows = conn.execute(
        """
        SELECT alumni.*, outreach_status.alum_id, outreach_status.sent_at AS status_sent_at, outreach_status.status AS outreach_status
        FROM outreach_status
        JOIN alumni ON alumni.id = outreach_status.alum_id
        WHERE outreach_status.status = 'sent' AND outreach_status.sent_at < ?
        ORDER BY outreach_status.sent_at ASC
        """,
        (cutoff,),
    ).fetchall()
    return [dict(row) for row in rows]


def list_company_ids_with_interview_status(conn: sqlite3.Connection) -> set[int]:
    rows = conn.execute(
        """
        SELECT DISTINCT alumni.company_id
        FROM outreach_status
        JOIN alumni ON alumni.id = outreach_status.alum_id
        WHERE outreach_status.status = 'interview'
        """
    ).fetchall()
    return {row["company_id"] for row in rows}
