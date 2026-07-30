import sqlite3
from datetime import datetime, timedelta, timezone

from app.companies import list_companies
from app import status as status_module

STALE_THRESHOLD_DAYS = 7
INTERVIEW_BONUS = 0.15


def is_stale(scores_updated_at: str | None) -> bool:
    if scores_updated_at is None:
        return True
    updated = datetime.fromisoformat(scores_updated_at)
    return datetime.now(timezone.utc) - updated > timedelta(days=STALE_THRESHOLD_DAYS)


def get_weights(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT * FROM ranking_weights WHERE id = 1").fetchone()
    return dict(row)


def update_weights(
    conn: sqlite3.Connection,
    weight_fit: float,
    weight_stability_growth: float,
    weight_brand_equity: float,
) -> None:
    conn.execute(
        """
        UPDATE ranking_weights
        SET weight_fit = ?, weight_stability_growth = ?, weight_brand_equity = ?
        WHERE id = 1
        """,
        (weight_fit, weight_stability_growth, weight_brand_equity),
    )
    conn.commit()


def compute_weighted_score(
    fit_score: float | None,
    stability_score: float | None,
    growth_score: float | None,
    brand_equity_score: float | None,
    weights: dict,
) -> float | None:
    if fit_score is None and stability_score is None and growth_score is None and brand_equity_score is None:
        return None

    total_weight = (
        weights["weight_fit"] + weights["weight_stability_growth"] + weights["weight_brand_equity"]
    )
    if total_weight == 0:
        return None

    stability_growth_values = [v for v in (stability_score, growth_score) if v is not None]
    stability_growth = sum(stability_growth_values) / len(stability_growth_values) if stability_growth_values else 0.0

    w_fit = weights["weight_fit"] / total_weight
    w_stability_growth = weights["weight_stability_growth"] / total_weight
    w_brand = weights["weight_brand_equity"] / total_weight

    return (
        w_fit * (fit_score or 0.0)
        + w_stability_growth * stability_growth
        + w_brand * (brand_equity_score or 0.0)
    )


def get_ranked_companies(conn: sqlite3.Connection) -> list[dict]:
    weights = get_weights(conn)
    companies = list_companies(conn)
    interview_company_ids = status_module.list_company_ids_with_interview_status(conn)
    for company in companies:
        score = compute_weighted_score(
            company.get("fit_score"),
            company.get("stability_score"),
            company.get("growth_score"),
            company.get("brand_equity_score"),
            weights,
        )
        has_interview = company["id"] in interview_company_ids
        if score is not None and has_interview:
            score = min(1.0, score + INTERVIEW_BONUS)
        company["weighted_score"] = score
        company["has_interview"] = has_interview
    return sorted(
        companies,
        key=lambda c: (c["weighted_score"] is None, -(c["weighted_score"] or 0.0)),
    )
