import os
import sqlite3
from pathlib import Path

SCHEMA_PATH = Path(__file__).parent / "schema.sql"

_COMPANY_SCORE_COLUMNS = {
    "fit_score": "REAL",
    "fit_rationale": "TEXT",
    "stability_rationale": "TEXT",
    "growth_rationale": "TEXT",
    "brand_equity_rationale": "TEXT",
    "scores_updated_at": "TEXT",
}

_ALUMNI_COLUMNS = {
    "email": "TEXT",
}


def get_connection(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or os.environ.get("DB_PATH", "./data/app.db")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    with open(SCHEMA_PATH) as f:
        conn.executescript(f.read())
    conn.commit()


def run_migrations(conn: sqlite3.Connection) -> None:
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(companies)")}
    for column, sql_type in _COMPANY_SCORE_COLUMNS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE companies ADD COLUMN {column} {sql_type}")
    conn.commit()

    existing_alumni = {row["name"] for row in conn.execute("PRAGMA table_info(alumni)")}
    for column, sql_type in _ALUMNI_COLUMNS.items():
        if column not in existing_alumni:
            conn.execute(f"ALTER TABLE alumni ADD COLUMN {column} {sql_type}")
    conn.commit()
