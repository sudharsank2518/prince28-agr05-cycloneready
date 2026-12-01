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

## 250-token stretch benchmark

Repeated the benchmark with `CHUNK_TOKENS=250` and the same 60-token overlap.

| Metric | Fixed | Structure-aware |
|---|---:|---:|
| Chunks | 25,700 | 25,932 |
| Average tokens | 227.7 | 224.7 |
| Maximum tokens | 250 | 386 |
| Over 250 tokens | 0 | 24 |

Compared with the 400-token baseline, the smaller target increased the number of chunks by approximately 56% for fixed chunking and 55% for structure-aware chunking.

## Oversized chunk investigation

The 24 structure-aware chunks exceeding the 250-token target were traced to five PDFs:

| Document | Oversized chunks | Maximum tokens |
|---|---:|---:|
| Cyclone Risk Management Training Module | 13 | 386 |
| IMD Cyclone Warning SOP | 6 | 284 |
| Urban Flooding Guidelines | 2 | 332 |
| NDMA Management of Floods | 2 | 256 |
| NIDM Training Module Urban Risk Mitigation | 1 | 254 |

Inspected all 13 oversized chunks in the document with the highest count. All were classified as `table` chunks. They included training schedules, hazard classifications, responsibility matrices, evacuation arrangements and cyclone response statistics.

The 24 oversized chunks represent approximately 0.09% of all structure-aware chunks in the 250-token benchmark.

## Stretch evaluation decision

Keep the 400-token structure-aware configuration as the production default.

The 250-token experiment creates substantially more chunks. Its oversized structure-aware chunks are concentrated in long tables, where preserving related rows and context can be more useful than forcing a strict token limit.

Do not split these tables blindly. Revisit table-specific splitting when retrieval-quality evaluation is available, using questions that require information from multiple rows.


## Semantic chunking — deferred

Semantic chunking was not implemented in Day 11.

The current project does not contain an embedding model, sentence-transformer integration, or vector-search implementation. Introducing semantic chunking now would add model dependencies, embedding computation, processing cost and configuration complexity before a retrieval-quality baseline is available.

Structure-aware chunking is the current choice because it preserves document headings and structural blocks such as tables and lists.

Semantic chunking can be reconsidered in a later retrieval milestone. It should be compared against the current structure-aware baseline using representative CycloneReady questions, retrieval relevance, answer quality, latency and processing cost.
