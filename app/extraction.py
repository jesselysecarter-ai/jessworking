import base64
import json
import os

import anthropic

from app.json_utils import strip_markdown_fences

MODEL = "claude-sonnet-5"

ALUM_PROMPT = """You are extracting structured data from a screenshot of a LinkedIn profile.
Return ONLY a JSON object (no markdown fences, no commentary) with exactly these keys:
full_name (string), linkedin_url (string or null), current_title (string or null),
connection_context_guess (string or null), education (array of objects with school, degree, grad_year),
experience (array of objects with company_name, title, start_date, end_date).
If a field is not visible in the screenshot, use null (or an empty array for education/experience)."""

COMPANY_PROMPT = """You are extracting structured data from a screenshot of a company's LinkedIn or
website page. Return ONLY a JSON object (no markdown fences, no commentary) with exactly these keys:
name (string), industry (string or null), notes (string or null, any other relevant context visible).
If a field is not visible in the screenshot, use null."""


class ExtractionError(Exception):
    pass


def _call_claude(image_bytes: bytes, media_type: str, prompt: str) -> str:
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    encoded = base64.standard_b64encode(image_bytes).decode("utf-8")
    message = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": media_type, "data": encoded},
                    },
                    {"type": "text", "text": prompt},
                ],
            }
        ],
    )
    return message.content[0].text


def _parse_json_response(raw: str) -> dict:
    cleaned = strip_markdown_fences(raw)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise ExtractionError(f"Claude returned non-JSON response: {raw!r}") from e


def extract_alum_fields(image_bytes: bytes, media_type: str) -> dict:
    raw = _call_claude(image_bytes, media_type, ALUM_PROMPT)
    return _parse_json_response(raw)


def extract_company_fields(image_bytes: bytes, media_type: str) -> dict:
    raw = _call_claude(image_bytes, media_type, COMPANY_PROMPT)
    return _parse_json_response(raw)
