# Day 11 — Chunking Evaluation

## Dataset

- 10 parsed documents: 9 PDFs and 1 cyclone CSV dataset.
- Total: 6,769 pages.
- The cyclone CSV accounts for 5,401 pages, so PDF results are also compared separately.

## 400-token benchmark

| Metric | Fixed | Structure-aware |
|---|---:|---:|
| Chunks | 16,518 | 16,786 |
| Average tokens | 320.7 | 314.7 |
| Maximum tokens | 400 | 407 |
| Over 400 tokens | 0 | 3 |

## PDF-only benchmark

Nine PDFs, 1,368 pages.

| Metric | Fixed | Structure-aware |
|---|---:|---:|
| Chunks | 2,614 | 2,882 |
| Average tokens | 304.4 | 270.7 |
| Maximum tokens | 400 | 407 |
| Over 400 tokens | 0 | 3 |
| Table chunks | 0 | 402 |
| List chunks | 0 | 6 |
| Chunks retaining headings | 2,601 | 2,868 |

## Manual inspection

Inspected 10 representative structure-aware chunk previews:
- One sample from each of the nine PDFs.
- One additional table chunk.
- The samples retained heading metadata.
- The table sample was emitted as a separate `table` chunk.

## Decision

Use structure-aware chunking as the default strategy.

Reasoning:
- It retains heading metadata and identifies table and list blocks.
- It produced 402 table chunks and 6 list chunks in the PDF corpus.
- Its average PDF chunk size was 270.7 tokens.
- Only 3 chunks exceeded the 400-token target, with a maximum of 407.

Fixed chunking produces fewer chunks and strictly respects the token target, but it does not preserve table or list block types. The small structure-aware size overrun is accepted in exchange for better document structure preservation.

## Configuration

- Strategy: `structure`
- Target: 400 tokens
- Overlap: 60 tokens
