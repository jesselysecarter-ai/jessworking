import sqlite3
from difflib import SequenceMatcher

from app.alumni import list_alumni

NAME_MATCH_THRESHOLD = 0.85


def _normalized(name: str) -> str:
    return " ".join(name.strip().lower().split())


def find_duplicate_alum(
    conn: sqlite3.Connection,
    full_name: str,
    company_id: int,
    linkedin_url: str | None = None,
) -> dict | None:
    if linkedin_url:
        row = conn.execute(
            "SELECT * FROM alumni WHERE linkedin_url = ?", (linkedin_url,)
        ).fetchone()
        if row:
            return dict(row)

    candidate = _normalized(full_name)
    for alum in list_alumni(conn, company_id=company_id):
        existing = _normalized(alum["full_name"])
        if SequenceMatcher(None, candidate, existing).ratio() >= NAME_MATCH_THRESHOLD:
            return alum
    return None
