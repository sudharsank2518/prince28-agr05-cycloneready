"""Unit tests for document chunking."""

import pytest

from cycloneready.ingest.chunk import chunk_document, estimate_tokens
from cycloneready.ingest.parse import ParsedDoc, ParsedPage


def make_document(text: str, headings: list[str] | None = None) -> ParsedDoc:
    return ParsedDoc(
        parser="test",
        kind="pdf",
        title="Test document",
        pages=[
            ParsedPage(
                page_no=1,
                text=text,
                headings=headings or [],
            )
        ],
    )


def test_estimate_tokens():
    assert estimate_tokens("1234") == 1
    assert estimate_tokens("12345678") == 2
    assert estimate_tokens("") == 1


def test_fixed_strategy_creates_chunks_with_overlap():
    parsed = make_document("alpha beta gamma delta epsilon zeta eta theta")

    chunks = chunk_document(
        parsed,
        strategy="fixed",
        chunk_tokens=4,
        chunk_overlap=1,
    )

    assert len(chunks) > 1
    assert all(chunk.strategy == "fixed" for chunk in chunks)
    assert all(chunk.tokens > 0 for chunk in chunks)
    assert all(chunk.text.strip() for chunk in chunks)

    # Overlapping windows should retain some shared content.
    assert any(
        set(chunks[index].text.split()) & set(chunks[index + 1].text.split())
        for index in range(len(chunks) - 1)
    )


def test_structure_strategy_preserves_headings():
    parsed = make_document(
        "First paragraph about cyclone safety.\n\nSecond paragraph about evacuation.",
        headings=["Cyclone Preparedness", "Evacuation"],
    )

    chunks = chunk_document(parsed, strategy="structure")

    assert chunks
    assert all(chunk.headings == ["Cyclone Preparedness", "Evacuation"] for chunk in chunks)


def test_chunks_use_document_title_when_page_has_no_heading():
    parsed = make_document("Front matter without a detected heading.")

    chunks = chunk_document(parsed, strategy="structure")

    assert chunks
    assert all(chunk.headings == ["Test document"] for chunk in chunks)


def test_structure_strategy_detects_markdown_table():
    parsed = make_document(
        "Safety information:\n\n"
        "| Warning | Action |\n"
        "|---|---|\n"
        "| Alert | Prepare |\n"
        "| Warning | Evacuate |"
    )

    chunks = chunk_document(parsed, strategy="structure")

    table_chunks = [chunk for chunk in chunks if chunk.kind == "table"]

    assert table_chunks
    assert "| Warning | Action |" in table_chunks[0].text
    assert "| Alert | Prepare |" in table_chunks[0].text


def test_structure_strategy_preserves_small_code_block():
    code = "```python\nprint('cyclone safety')\n```"
    parsed = make_document(code)

    chunks = chunk_document(parsed, strategy="structure")

    assert len(chunks) == 1
    assert chunks[0].kind == "code"
    assert chunks[0].text == code


def test_chunk_hash_is_sha256():
    parsed = make_document("Cyclone preparedness information.")

    chunks = chunk_document(parsed)

    assert len(chunks[0].sha256) == 64
    assert all(char in "0123456789abcdef" for char in chunks[0].sha256)


def test_invalid_strategy_is_rejected():
    with pytest.raises(ValueError):
        chunk_document(make_document("Some text"), strategy="semantic")


def test_invalid_chunk_settings_are_rejected():
    parsed = make_document("Some text")

    with pytest.raises(ValueError):
        chunk_document(parsed, chunk_tokens=0)

    with pytest.raises(ValueError):
        chunk_document(parsed, chunk_tokens=10, chunk_overlap=10)


def test_structure_strategy_repeats_table_header_when_splitting():
    header = "| Item | Action |"
    separator = "|------|--------|"
    rows = [
        "| A | Check drains and clear debris |",
        "| B | Move supplies to higher ground |",
        "| C | Prepare emergency contact list |",
    ]

    parsed = make_document("\n".join([header, separator, *rows]))

    chunks = chunk_document(
        parsed,
        strategy="structure",
        chunk_tokens=20,
        chunk_overlap=2,
    )

    assert len(chunks) > 1
    assert all(chunk.kind == "table" for chunk in chunks)

    for chunk in chunks:
        assert header in chunk.text
        assert separator in chunk.text
        assert chunk.tokens <= 20

    combined_text = "\n".join(chunk.text for chunk in chunks)

    for row in rows:
        assert combined_text.count(row) == 1
