import os

import httpx

APOLLO_MATCH_URL = "https://api.apollo.io/api/v1/people/match"


class ApolloError(Exception):
    pass


def _call_apollo(first_name: str, last_name: str, organization_name: str) -> dict:
    api_key = os.environ.get("APOLLO_API_KEY")
    if not api_key:
        raise ApolloError("APOLLO_API_KEY is not set")

    response = httpx.post(
        APOLLO_MATCH_URL,
        headers={"x-api-key": api_key, "Content-Type": "application/json"},
        json={
            "first_name": first_name,
            "last_name": last_name,
            "organization_name": organization_name,
            "reveal_personal_emails": False,
        },
        timeout=15,
    )
    response.raise_for_status()
    return response.json()


def find_email(full_name: str, company_name: str) -> str | None:
    """Look up an alum's email via Apollo's People Match API. Returns None on any
    failure or no-match — this is a best-effort enrichment, never a hard dependency."""
    parts = full_name.strip().split(None, 1)
    if not parts:
        return None
    first_name = parts[0]
    last_name = parts[1] if len(parts) > 1 else ""

    try:
        data = _call_apollo(first_name, last_name, company_name)
    except (ApolloError, httpx.HTTPError):
        return None

    person = data.get("person") or {}
    email = person.get("email")
    if not email or email in ("email_not_unlocked@domain.com",):
        return None
    return email
