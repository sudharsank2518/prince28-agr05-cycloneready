"""Create searchable chunks from parsed documents."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from cycloneready.ingest.parse import ParsedDoc, ParsedPage

CHARS_PER_TOKEN = 4


@dataclass
class ChunkData:
    """A chunk ready to be stored in the database."""

    strategy: str
    ordinal: int
    kind: str
    page_no: int
    page_end: int
    headings: list[str]
    metadata: dict
    tokens: int
    sha256: str
    text: str


def estimate_tokens(value: str) -> int:
    """Estimate tokens using approximately four characters per token."""
    return max(1, (len(value) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN)


def _split_text(value: str, max_chars: int, overlap_chars: int) -> list[str]:
    """Split oversized text into overlapping, word-safe windows."""
    value = value.strip()
    if not value:
        return []

    result = []
    start = 0

    while start < len(value):
        end = min(start + max_chars, len(value))

        if end < len(value):
            boundary = value.rfind(" ", start + max_chars // 2, end)
            if boundary > start:
                end = boundary

        piece = value[start:end].strip()
        if piece:
            result.append(piece)

        if end >= len(value):
            break

        start = max(start + 1, end - overlap_chars)

    return result


def _fixed_chunks(
    page: ParsedPage,
    max_chars: int,
    overlap_chars: int,
) -> list[tuple[str, str]]:
    return [(piece, "text") for piece in _split_text(page.text, max_chars, overlap_chars)]


def _page_blocks(page: ParsedPage) -> list[tuple[str, str]]:
    """Separate paragraphs, lists, tables and fenced code blocks."""
    lines = page.text.splitlines()
    blocks: list[tuple[str, str]] = []
    current: list[str] = []
    current_kind = "text"
    in_code = False

    def flush() -> None:
        nonlocal current
        value = "\n".join(current).strip()
        if value:
            blocks.append((value, current_kind))
        current = []

    for line in lines:
        stripped = line.strip()

        if stripped.startswith(("```", "~~~")):
            if not in_code:
                flush()
                current_kind = "code"
                in_code = True

            current.append(line)

            if in_code and len(current) > 1:
                flush()
                in_code = False
                current_kind = "text"

            continue

        if in_code:
            current.append(line)
            continue

        is_table = stripped.startswith("|") or bool(re.match(r"^\|?[\s:|-]+\|$", stripped))
        is_list = bool(re.match(r"^\s*(?:[-*+]|\d+[.)])\s+", line))

        kind = "table" if is_table else "list" if is_list else "text"

        if not stripped:
            flush()
            current_kind = "text"
            continue

        if current and kind != current_kind:
            flush()

        current_kind = kind
        current.append(line)

    flush()
    return blocks


def _structure_chunks(
    page: ParsedPage,
    max_chars: int,
    overlap_chars: int,
) -> list[tuple[str, str]]:
    """Pack complete structural blocks without splitting ordinary blocks."""
    result: list[tuple[str, str]] = []
    current: list[str] = []
    current_kinds: list[str] = []
    current_length = 0

    def flush() -> None:
        nonlocal current, current_kinds, current_length

        value = "\n\n".join(current).strip()
        if value:
            kind = current_kinds[0] if len(set(current_kinds)) == 1 else "text"
            result.append((value, kind))

        current = []
        current_kinds = []
        current_length = 0

    for block, kind in _page_blocks(page):
        if len(block) > max_chars:
            flush()

            if kind == "table":
                lines = block.splitlines()
                header = lines[:2] if len(lines) > 2 else lines[:1]
                remaining = lines[len(header) :]
                row_groups = []
                group = list(header)
                size = sum(len(line) for line in group)

                for line in remaining:
                    if size + len(line) > max_chars and len(group) > len(header):
                        row_groups.append("\n".join(group))
                        group = list(header)
                        size = sum(len(item) for item in group)

                    group.append(line)
                    size += len(line)

                if group:
                    row_groups.append("\n".join(group))

                result.extend((part, kind) for part in row_groups)

            else:
                result.extend((part, kind) for part in _split_text(block, max_chars, overlap_chars))

            continue

        # Keep tables and code blocks separate from surrounding prose.
        if current and (
            current_length + len(block) + 2 > max_chars
            or kind in {"table", "code"}
            or current_kinds[-1] in {"table", "code"}
        ):
            flush()

        current.append(block)
        current_kinds.append(kind)
        current_length += len(block) + 2

    flush()
    return result


def chunk_document(
    parsed: ParsedDoc,
    strategy: str = "structure",
    chunk_tokens: int = 400,
    chunk_overlap: int = 60,
) -> list[ChunkData]:
    """Create fixed-window or structure-aware chunks from a parsed document."""
    if strategy not in {"fixed", "structure"}:
        raise ValueError("strategy must be 'fixed' or 'structure'")

    if chunk_tokens < 1:
        raise ValueError("chunk_tokens must be positive")

    if chunk_overlap < 0 or chunk_overlap >= chunk_tokens:
        raise ValueError("chunk_overlap must be between zero and chunk_tokens - 1")

    max_chars = chunk_tokens * CHARS_PER_TOKEN
    overlap_chars = chunk_overlap * CHARS_PER_TOKEN
    result: list[ChunkData] = []

    for page in parsed.pages:
        if strategy == "fixed":
            pieces = _fixed_chunks(page, max_chars, overlap_chars)
        else:
            pieces = _structure_chunks(page, max_chars, overlap_chars)

        for value, kind in pieces:
            normalized = value.strip()

            result.append(
                ChunkData(
                    strategy=strategy,
                    ordinal=len(result),
                    kind=kind,
                    page_no=page.page_no,
                    page_end=page.page_no,
                    headings=list(
                        page.headings or [parsed.title.strip() or f"Page {page.page_no}"]
                    ),
                    metadata={
                        "parser": parsed.parser,
                        "document_kind": parsed.kind,
                        "block_kind": kind,
                    },
                    tokens=estimate_tokens(normalized),
                    sha256=hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
                    text=normalized,
                )
            )

    return result
