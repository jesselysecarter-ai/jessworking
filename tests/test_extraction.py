import json
import pytest
from app import extraction


def test_extract_alum_fields_parses_claude_response(monkeypatch):
    fake_response = json.dumps({
        "full_name": "Jane Doe",
        "linkedin_url": "https://linkedin.com/in/janedoe",
        "current_title": "Senior Engineer",
        "connection_context_guess": None,
        "education": [{"school": "State University", "degree": "BS CS", "grad_year": 2015}],
        "experience": [{"company_name": "Prior Co", "title": "Junior Engineer", "start_date": "2015-06", "end_date": "2018-01"}],
    })
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_response)

    result = extraction.extract_alum_fields(b"fake-bytes", "image/png")

    assert result["full_name"] == "Jane Doe"
    assert result["education"][0]["school"] == "State University"
    assert result["experience"][0]["company_name"] == "Prior Co"


def test_extract_company_fields_parses_claude_response(monkeypatch):
    fake_response = json.dumps({"name": "Acme Corp", "industry": "Software", "notes": "Series C"})
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fake_response)

    result = extraction.extract_company_fields(b"fake-bytes", "image/png")

    assert result["name"] == "Acme Corp"
    assert result["industry"] == "Software"


def test_extract_alum_fields_raises_on_malformed_json(monkeypatch):
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: "not json")

    with pytest.raises(extraction.ExtractionError):
        extraction.extract_alum_fields(b"fake-bytes", "image/png")


def test_extract_alum_fields_strips_markdown_code_fences(monkeypatch):
    fake_response = json.dumps({
        "full_name": "Jane Acker",
        "linkedin_url": None,
        "current_title": "Digital Infrastructure Group at Crusoe",
        "connection_context_guess": "You both studied at Tufts University",
        "education": [{"school": "Tufts University", "degree": None, "grad_year": None}],
        "experience": [{"company_name": "Crusoe", "title": "Digital Infrastructure Group", "start_date": None, "end_date": None}],
    })
    fenced_response = f"```json\n{fake_response}\n```"
    monkeypatch.setattr(extraction, "_call_claude", lambda image_bytes, media_type, prompt: fenced_response)

    result = extraction.extract_alum_fields(b"fake-bytes", "image/png")

    assert result["full_name"] == "Jane Acker"
    assert result["education"][0]["school"] == "Tufts University"
