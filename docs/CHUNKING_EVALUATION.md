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

## 400-token histograms

Histograms were generated from all 10 parsed documents (9 PDFs and 1 cyclone CSV), using 50-token bands. The final `400+` band includes chunks of exactly 400 tokens.

| Token range | Fixed | Structure-aware |
|---|---:|---:|
| 0–49 | 61 | 166 |
| 50–99 | 3,249 | 3,323 |
| 100–149 | 205 | 305 |
| 150–199 | 197 | 265 |
| 200–249 | 188 | 231 |
| 250–299 | 213 | 254 |
| 300–349 | 178 | 218 |
| 350–399 | 10,536 | 10,463 |
| 400 and above | 1,691 | 1,561 |
| **Total** | **16,518** | **16,786** |

The `400+` histogram band must not be interpreted as the number of chunks exceeding the target. Exactly 400-token chunks are included in that band. The separate over-target counts are 0 for fixed chunking and 3 for structure-aware chunking.

## Reproducible PDF spot checks

Generated five PDF chunk samples per strategy using a fixed random seed of 11. The full-corpus benchmark and histograms still include the CSV dataset; only this manual review sample is restricted to PDF parsers.

### Fixed-size samples

1. **NDMA Management of Floods, page 105 — 399 tokens:** Partially understandable. Contains flood-insurance and embankment recommendations, but the chapter heading is split across lines and the chunk crosses a section boundary.
2. **NIDM Training Module on Urban Risk Mitigation, page 21 — 399 tokens:** Mostly understandable. Training constraints, programme objectives and learning objectives are present, although the preview begins without its full preceding context.
3. **NDMA Management of Floods, page 129 — 400 tokens:** Partial context. Contains bank-erosion committee recommendations, but starts with the tail of preceding material.
4. **NDMA Management of Floods, page 104 — 399 tokens:** Mostly understandable. Contains state coordination and funding recommendations, but starts mid-section.
5. **NIDM Climate Change Extreme Events Risk Reduction, page 77 — 116 tokens:** Partial context. Contains a useful explanation of vulnerability, but starts mid-word and ends at a heading.

### Structure-aware samples

1. **NDMA Management of Floods, page 70 — 96 tokens:** Good structural preservation. The river-basin flood-forecasting table retains its header, all rows and total.
2. **NIDM Climate Change Extreme Events Risk Reduction, page 138 — 400 tokens:** Mostly understandable. Related risk concepts and headings are retained, but the opening sentence is clipped and the final concept continues beyond the preview.
3. **NDMA Management of Floods, page 88 — 117 tokens:** Partial context. Contains the end of a paragraph about digitising documents followed by the `Action Plan for Capacity Building` heading.
4. **NDMA Management of Floods, page 70 — 400 tokens:** Good structural preservation. Retains the river-basin and state-wise flood-forecasting tables, their headings and totals.
5. **NDMA Management of Floods, page 156 — 399 tokens:** Partial and difficult to read. Legal provisions are present, but the extracted text has confusing ordering and duplicated or merged wording from the source layout.

### Spot-check findings

The samples show that structure-aware chunking can preserve complete tables and their headings as distinct structural content. However, it does not eliminate clipped paragraph boundaries or source PDF layout and extraction problems. Fixed-size chunks also contain useful content, but can begin or end in the middle of a section or table.

These are reproducible sample observations, not a claim that every generated chunk was manually inspected or that all structure-aware chunks are complete.

## 400-token worst-document investigation

Inspected the per-document structure-aware chunk statistics at the production target of 400 tokens with 60-token overlap.

| Document | Chunks | Over-target chunks | Maximum tokens |
|---|---:|---:|---:|
| IMD Cyclone Warning SOP | 388 | 2 | 407 |
| NDMA Management of Floods | 401 | 1 | 403 |
| All other documents | — | 0 | 400 |

The three over-target chunks are 3 out of 16,786 structure-aware chunks (approximately 0.02%).

The document with the most over-target chunks is the IMD Cyclone Warning SOP. Both oversized chunks are table blocks:

- Page 57: 404 tokens. A cyclone-naming table containing its panel-member and cyclone-name entries.
- Page 71: 407 tokens. A forecast-products table containing radar products, bulletins and forecast-model entries.

The next affected document is NDMA Management of Floods, with one 403-token chunk. The other documents have no chunks above the target.

**Decision:** Keep the IMD Cyclone Warning SOP in the corpus and retain the 400-token structure-aware default. The two IMD overruns are small and preserve useful table content. Splitting these tables solely to enforce a strict token ceiling could separate related entries and reduce their usefulness.

## Real table-question comparison

Used the parsed page 70 of `NDMA_Management_of_Floods` to compare both chunking strategies at 400 tokens with 60-token overlap.

**Question:** How many flood-forecasting stations are listed for the Ganga and its tributaries?

**Expected answer from the source table:** 87.

| Strategy | Observed result |
|---|---|
| Fixed | A 400-token chunk contains the table header and the Ganga row with answer 87, but also includes surrounding prose and another table. |
| Structure-aware | A separate 96-token chunk of kind `table` contains the table header, all river-basin rows, and the total of 175. |

Both strategies retain the answer and table header in this example. Structure-aware chunking provides a more compact, self-contained table chunk. This test demonstrates improved structural isolation; it does not show that fixed chunking fails to retrieve the answer.

## Persisted local PDF benchmark — 250-token stretch

After the in-memory stretch benchmark, rebuilt the structure-aware chunks at 250 tokens in the local Docker database. This persisted experiment covers 9 PDFs; it is separate from the earlier 10-document in-memory benchmark.

| Metric | Fixed (400) | Structure-aware (250) |
|---|---:|---:|
| Persisted chunks | 2,614 | 4,331 |
| Average tokens | 304.4 | 198.5 |
| Median tokens | Not recorded | 247 |
| Maximum tokens | 400 | 386 |
| Over target | 0 | 24 |
| Under 20 tokens | 36 | 77 |
| Exact duplicate hashes | 1 | 5 |

The fixed strategy remained at 400 tokens during this experiment. The structure-aware 250-token rebuild created 4,331 chunks across the 9 PDFs.

### Persisted 250-token structure-aware histogram

| Token range | Chunks |
|---|---:|
| 0–49 | 196 |
| 50–99 | 410 |
| 100–149 | 468 |
| 150–199 | 450 |
| 200–249 | 1,923 |
| 250 and above | 884 |
| Total | 4,331 |

The 250-and-above band includes chunks exactly at 250 tokens. There are 24 chunks strictly over the target, approximately 0.55% of the 4,331 chunks.

### Largest document by persisted chunk count

`NDMA_Management_of_Cyclones` has the most structure-aware chunks: 680.
It belongs in the corpus because cyclone management guidance is directly relevant to CycloneReady's disaster-preparedness purpose. A high chunk count reflects document size and useful coverage; it is not, by itself, a reason to remove the document.

### Persisted 250-token stretch decision

Retain the 400-token structure-aware default. The 250-token experiment reduced the median chunk size to 247 tokens, but produced 24 over-target chunks, 77 chunks under 20 tokens, and more persisted chunks overall. The oversized chunks are concentrated in structurally meaningful tables. The smaller target therefore does not justify changing the default.

## Tamil-specific 150-token stretch benchmark

The Day 11 instructions identify a limitation of the approximate character-based token estimate for Tamil text: dividing character count by four can substantially underestimate Tamil token counts. A separate structure-aware run was therefore performed with a 150-token target and the same 60-token overlap.

Command used:

```bash
uv run python scripts/chunk_local_corpus.py --strategy structure --tokens 150 --rebuild
```

The run processed all 9 PDFs and created 7,925 chunks.

### Persisted 150-token statistics

Statistics were calculated using the matching 150-token target:

```bash
uv run python scripts/chunk_stats.py --local --strategy structure --structure-target 150
```

| Metric | Structure-aware (150) |
|---|---:|
| PDFs processed | 9 |
| Chunks | 7,925 |
| Average tokens | 134.4 |
| Median tokens | 149 |
| Minimum tokens | 1 |
| Maximum tokens | 386 |
| Strictly over 150 tokens | 79 |
| Under 20 tokens | 117 |
| Exact duplicate hashes | 7 |

### 150-token histogram

| Token range | Chunks |
|---|---:|
| 0–49 | 269 |
| 50–99 | 781 |
| 100–149 | 4,747 |
| 150 and above | 2,128 |
| Total | 7,925 |

The `150 and above` histogram band includes chunks exactly at 150 tokens. The separate strict over-target count is 79.

### Per-document over-target results

| Document | Chunks | Over 150 | Maximum tokens |
|---|---:|---:|---:|
| NDMA Management of Cyclones | 1,317 | 0 | 150 |
| Urban Flooding Guidelines | 1,284 | 5 | 332 |
| NDMA Management of Floods | 1,104 | 4 | 152 |
| NIDM Training Module Urban Risk Mitigation | 1,091 | 20 | 196 |
| IMD Cyclone Warning SOP | 1,064 | 18 | 284 |
| NIDM Climate Change Extreme Events Risk Reduction | 812 | 0 | 150 |
| Cyclone Risk Management Training Module | 664 | 32 | 386 |
| Tamil Nadu State Disaster Management Policy 2023 | 302 | 0 | 150 |
| SDRF Guidelines 2026 | 287 | 0 | 150 |

### Comparison across persisted structure-aware targets

| Metric | 150 tokens | 250 tokens | 400 tokens |
|---|---:|---:|---:|
| Chunks | 7,925 | 4,331 | 2,882 |
| Average tokens | 134.4 | 198.5 | 270.7 |
| Median tokens | 149 | 247 | 300 |
| Maximum tokens | 386 | 386 | 407 |
| Strictly over target | 79 | 24 | 3 |
| Under 20 tokens | 117 | 77 | 58 |
| Exact duplicate hashes | 7 | 5 | 4 |

The 150-token run produced approximately 2.75 times as many chunks as the 400-token run. It reduced the average and median chunk sizes, but did not eliminate oversized structure-aware chunks because some structural blocks, particularly tables, remain larger than the target.

The 150-token experiment demonstrates the effect of a smaller target on chunk distribution. It does not independently prove an exact Tamil character-to-token ratio or demonstrate improved Tamil retrieval quality.

### Restoration of the production configuration

After the 150-token experiment, the local PDF corpus was rebuilt using the production configuration:

```bash
uv run python scripts/chunk_local_corpus.py --strategy structure --tokens 400 --rebuild
```

The restoration processed all 9 PDFs and created/replaced 2,882 chunks.

**Decision:** Retain structure-aware chunking with a 400-token target and 60-token overlap. The 150-token run is retained as a Tamil-specific stretch evaluation, not as the production configuration. Its substantially higher chunk count and remaining structural overruns do not justify changing the default.

## Final section-path completeness and validation

A persisted-corpus audit found 13 fixed and 14 structure-aware chunks with empty heading paths. Inspection showed these were front-matter pages (cover/title pages, publication details and Roman-numeral pages), rather than substantive sections with lost headings.

The chunker now preserves detected headings and uses the parsed document title as a document-level fallback only when a page has no detected heading. A page-number fallback is used only if the document title is blank. A regression test covers the missing-heading behavior.

Both strategies were rebuilt in the local Docker database at 400 tokens with 60-token overlap.

| Final persisted check | Fixed | Structure-aware |
|---|---:|---:|
| Chunks | 2,614 | 2,882 |
| Empty section paths | 0 | 0 |
| Missing page numbers | 0 | 0 |
| Document-title fallback paths | 13 | 14 |

All 5,496 persisted chunks have non-empty section paths and page numbers. The 27 document-title fallbacks are explicitly document-level paths for front matter, not inferred subsection headings.

Post-fix validation: 185 unit tests passed, 29 integration tests passed, Ruff checks passed, and all 149 checked files were formatted. The live worker integration remains unverified because the deployed API had no eligible new or retryable document; see the Day 11 notes for the investigation and limitation.
