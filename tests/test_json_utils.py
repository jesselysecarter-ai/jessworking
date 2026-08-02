from app.json_utils import strip_markdown_fences


def test_strip_markdown_fences_removes_json_fence():
    text = '```json\n{"a": 1}\n```'
    assert strip_markdown_fences(text) == '{"a": 1}'


def test_strip_markdown_fences_removes_bare_fence():
    text = '```\n{"a": 1}\n```'
    assert strip_markdown_fences(text) == '{"a": 1}'


def test_strip_markdown_fences_leaves_unfenced_text_unchanged():
    text = '{"a": 1}'
    assert strip_markdown_fences(text) == '{"a": 1}'


def test_strip_markdown_fences_strips_surrounding_whitespace():
    text = '  \n```json\n{"a": 1}\n```\n  '
    assert strip_markdown_fences(text) == '{"a": 1}'
