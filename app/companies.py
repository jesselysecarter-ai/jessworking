import sqlite3
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_company(
    conn: sqlite3.Connection,
    name: str,
    status: str,
    industry: str | None = None,
    notes: str | None = None,
) -> int:
    now = _now()
    cur = conn.execute(
        """
        INSERT INTO companies (name, status, industry, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (name, status, industry, notes, now, now),
    )
    conn.commit()
    return cur.lastrowid


def get_company(conn: sqlite3.Connection, company_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM companies WHERE id = ?", (company_id,)
    ).fetchone()
    return dict(row) if row else None


def list_companies(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT * FROM companies ORDER BY name").fetchall()
    return [dict(row) for row in rows]


def find_company_by_name(conn: sqlite3.Connection, name: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM companies WHERE LOWER(name) = LOWER(?)", (name,)
    ).fetchone()
    return dict(row) if row else None


def update_company_details(
    conn: sqlite3.Connection,
    company_id: int,
    industry: str | None = None,
    notes: str | None = None,
) -> None:
    conn.execute(
        """
        UPDATE companies
        SET industry = COALESCE(?, industry),
            notes = COALESCE(?, notes),
            updated_at = ?
        WHERE id = ?
        """,
        (industry, notes, _now(), company_id),
    )
    conn.commit()


def update_company_scores(
    conn: sqlite3.Connection,
    company_id: int,
    stability_score: float | None = None,
    growth_score: float | None = None,
    brand_equity_score: float | None = None,
) -> None:
    conn.execute(
        """
        UPDATE companies
        SET stability_score = COALESCE(?, stability_score),
            growth_score = COALESCE(?, growth_score),
            brand_equity_score = COALESCE(?, brand_equity_score),
            updated_at = ?
        WHERE id = ?
        """,
        (stability_score, growth_score, brand_equity_score, _now(), company_id),
    )
    conn.commit()
