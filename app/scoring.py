import json
import os
import sqlite3
from datetime import datetime, timezone

import anthropic

from app.companies import get_company
from app.resume import get_resume
from app.json_utils import strip_markdown_fences

MODEL = "claude-sonnet-5"

RESEARCH_PROMPT_TEMPLATE = """You are researching a company to help a job seeker evaluate it as a target.
Use web search to find current, factual information about "{company_name}"
(industry: {industry}; notes: {notes}).

{resume_section}

Return ONLY a JSON object (no markdown fences, no commentary) with exactly these keys:
fit_score (0.0-1.0 or null if no resume was provided), fit_rationale (one sentence or null),
stability_score (0.0-1.0, based on financial stability/tenure in market), stability_rationale (one sentence),
growth_score (0.0-1.0, based on headcount/revenue growth trends), growth_rationale (one sentence),
brand_equity_score (0.0-1.0, based on industry reputation and career longevity value), brand_equity_rationale (one sentence)."""


class ScoringError(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _call_claude_research(
    company_name: str,
    industry: str | None,
    notes: str | None,
    resume_text: str | None,
) -> str:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resume_section = (
        f"The candidate's resume:\n{resume_text}"
        if resume_text
        else "No resume was provided — set fit_score and fit_rationale to null."
    )
    prompt = RESEARCH_PROMPT_TEMPLATE.format(
        company_name=company_name,
        industry=industry or "unknown",
        notes=notes or "none",
        resume_section=resume_section,
    )
    message = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        tools=[{"type": "web_search_20250305", "name": "web_search"}],
        messages=[{"role": "user", "content": prompt}],
    )
    return message.content[-1].text


def score_company(conn: sqlite3.Connection, company_id: int) -> dict:
    company = get_company(conn, company_id)
    resume = get_resume(conn)
    resume_text = resume["raw_text"] if resume else None

    raw = _call_claude_research(
        company["name"], company["industry"], company["notes"], resume_text
    )
    try:
        parsed = json.loads(strip_markdown_fences(raw))
    except json.JSONDecodeError as e:
        raise ScoringError(f"Claude returned non-JSON response: {raw!r}") from e

    conn.execute(
        """
        UPDATE companies
        SET fit_score = ?, fit_rationale = ?,
            stability_score = ?, stability_rationale = ?,
            growth_score = ?, growth_rationale = ?,
            brand_equity_score = ?, brand_equity_rationale = ?,
            scores_updated_at = ?
        WHERE id = ?
        """,
        (
            parsed.get("fit_score"), parsed.get("fit_rationale"),
            parsed.get("stability_score"), parsed.get("stability_rationale"),
            parsed.get("growth_score"), parsed.get("growth_rationale"),
            parsed.get("brand_equity_score"), parsed.get("brand_equity_rationale"),
            _now(), company_id,
        ),
    )
    conn.commit()
    return parsed
