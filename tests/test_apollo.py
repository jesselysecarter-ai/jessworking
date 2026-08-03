import httpx
import pytest

from app import apollo


def test_find_email_returns_email_on_match(monkeypatch):
    monkeypatch.setattr(
        apollo, "_call_apollo",
        lambda first_name, last_name, organization_name: {"person": {"email": "jane@acme.com"}},
    )

    result = apollo.find_email("Jane Doe", "Acme Corp")

    assert result == "jane@acme.com"


def test_find_email_splits_full_name_correctly(monkeypatch):
    captured = {}

    def fake_call(first_name, last_name, organization_name):
        captured["first_name"] = first_name
        captured["last_name"] = last_name
        captured["organization_name"] = organization_name
        return {"person": {"email": "jane@acme.com"}}

    monkeypatch.setattr(apollo, "_call_apollo", fake_call)
    apollo.find_email("Jane Middle Doe", "Acme Corp")

    assert captured["first_name"] == "Jane"
    assert captured["last_name"] == "Middle Doe"
    assert captured["organization_name"] == "Acme Corp"


def test_find_email_returns_none_when_no_person_found(monkeypatch):
    monkeypatch.setattr(apollo, "_call_apollo", lambda first_name, last_name, organization_name: {})
    assert apollo.find_email("Jane Doe", "Acme Corp") is None


def test_find_email_returns_none_when_email_locked(monkeypatch):
    monkeypatch.setattr(
        apollo, "_call_apollo",
        lambda first_name, last_name, organization_name: {"person": {"email": "email_not_unlocked@domain.com"}},
    )
    assert apollo.find_email("Jane Doe", "Acme Corp") is None


def test_find_email_returns_none_on_apollo_error(monkeypatch):
    def raise_error(first_name, last_name, organization_name):
        raise apollo.ApolloError("no API key")

    monkeypatch.setattr(apollo, "_call_apollo", raise_error)
    assert apollo.find_email("Jane Doe", "Acme Corp") is None


def test_find_email_returns_none_on_http_error(monkeypatch):
    def raise_error(first_name, last_name, organization_name):
        raise httpx.HTTPStatusError("boom", request=None, response=None)

    monkeypatch.setattr(apollo, "_call_apollo", raise_error)
    assert apollo.find_email("Jane Doe", "Acme Corp") is None


def test_call_apollo_raises_when_api_key_unset(monkeypatch):
    monkeypatch.delenv("APOLLO_API_KEY", raising=False)
    with pytest.raises(apollo.ApolloError):
        apollo._call_apollo("Jane", "Doe", "Acme Corp")
