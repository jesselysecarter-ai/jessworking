import sqlite3
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_alum(
    conn: sqlite3.Connection,
    company_id: int,
    full_name: str,
    linkedin_url: str | None = None,
    current_title: str | None = None,
    connection_context: str | None = None,
) -> int:
    now = _now()
    cur = conn.execute(
        """
        INSERT INTO alumni (company_id, full_name, linkedin_url, current_title, connection_context, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (company_id, full_name, linkedin_url, current_title, connection_context, now, now),
    )
    conn.commit()
    return cur.lastrowid


def add_education(
    conn: sqlite3.Connection,
    alum_id: int,
    school: str,
    degree: str | None = None,
    grad_year: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO alumni_education (alum_id, school, degree, grad_year) VALUES (?, ?, ?, ?)",
        (alum_id, school, degree, grad_year),
    )
    conn.commit()
    return cur.lastrowid


def add_experience(
    conn: sqlite3.Connection,
    alum_id: int,
    company_name: str,
    title: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO alumni_experience (alum_id, company_name, title, start_date, end_date) VALUES (?, ?, ?, ?, ?)",
        (alum_id, company_name, title, start_date, end_date),
    )
    conn.commit()
    return cur.lastrowid


def get_alum(conn: sqlite3.Connection, alum_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM alumni WHERE id = ?", (alum_id,)).fetchone()
    if not row:
        return None
    alum = dict(row)
    alum["education"] = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM alumni_education WHERE alum_id = ?", (alum_id,)
        ).fetchall()
    ]
    alum["experience"] = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM alumni_experience WHERE alum_id = ?", (alum_id,)
        ).fetchall()
    ]
    return alum


def list_alumni(conn: sqlite3.Connection, company_id: int | None = None) -> list[dict]:
    if company_id is not None:
        rows = conn.execute(
            "SELECT * FROM alumni WHERE company_id = ? ORDER BY full_name", (company_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM alumni ORDER BY full_name").fetchall()
    return [dict(row) for row in rows]


def update_email(conn: sqlite3.Connection, alum_id: int, email: str | None) -> None:
    normalized_email = email.strip().lower() if email is not None else None
    conn.execute(
        "UPDATE alumni SET email = ?, updated_at = ? WHERE id = ?",
        (normalized_email, _now(), alum_id),
    )
    conn.commit()


def find_alum_by_email(conn: sqlite3.Connection, email: str) -> dict | None:
    normalized_email = email.strip().lower() if email is not None else None
    row = conn.execute("SELECT * FROM alumni WHERE email = ?", (normalized_email,)).fetchone()
    return dict(row) if row else None
