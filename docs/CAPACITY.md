# CycloneReady Capacity Estimate

## Current measured corpus

Measurements from the local PostgreSQL database:

| Metric | Measured value |
|---|---:|
| Documents in database | 29 |
| PDF pages | 1,368 |
| Structure chunk rows | 2,882 |
| Unique structure chunks (SHA-256) | 2,878 |
| Total chunk tokens | 780,054 |
| Average tokens per structure chunk | 270.7 |
| Largest structure chunk | 407 tokens |
| PostgreSQL database size | 32.65 MiB |

The database contains both structured records and PDF documents. The page count refers to the parsed PDF corpus. Chunk measurements use the `structure` strategy and exclude parent chunks.

## Embedding measurements

The selected local embedding model is `BAAI/bge-base-en-v1.5`.

| Model | Dimensions | Cached vectors | Coverage | Estimated vector payload |
|---|---:|---:|---:|---:|
| BGE Base (local, structure) | 768 | 2,878 | 100% | 8.43 MiB |
| BGE Base (local, fixed) | 768 | 2,613 | 100% | 7.66 MiB |
| Gemini Embedding 001 | 768 | 994 | 34.5% | 2.91 MiB |
| Multilingual MPNet (local, structure) | 768 | 2,878 | 100% | 8.43 MiB |

Vector payload is estimated using 4 bytes per dimension (float32). These estimates exclude database row overhead, indexes and other PostgreSQL storage.

The `embedding_cache` table currently occupies 16.59 MiB. This is larger than the 8.43 MiB raw BGE structure-vector payload because PostgreSQL storage includes additional overhead.

## Retrieval evaluation

The retrieval evaluation set contains 10 questions: 9 answerable and 1 unanswerable.

### Fixed vs structure-aware chunking

Both strategies were evaluated using the same BGE Base model, 10 questions and 768 dimensions.

| Metric | Structure | Fixed |
|---|---:|---:|
| Unique chunks | 2,878 | 2,613 |
| Cache coverage | 100% | 100% |
| Estimated vector payload | 8.43 MiB | 7.66 MiB |
| Hit@5 | 0.778 (7/9) | 0.778 (7/9) |
| MRR | 0.556 | 0.522 |
| Average query embedding time | 25.39 ms | 27.21 ms |
| Average retrieval time | 350.82 ms | 313.61 ms |
| Unanswerable R06 top score | 0.6301 | 0.6301 |

Both strategies retrieved an expected target in the top five for 7 of 9 answerable questions. Structure-aware chunking achieved a slightly higher MRR, indicating somewhat better ranking of relevant results overall. Fixed chunking used 265 fewer unique chunks and had lower measured retrieval latency in this run.

Structure-aware chunking is the modest ranking-quality winner in this evaluation. The difference is small and should not be treated as statistically conclusive.

### Embedding model selection

BGE Base results on the complete 2,878-chunk structure corpus:

- Hit@5: 0.778 (7 of 9 answerable questions)
- Mean Reciprocal Rank (MRR): 0.556
- Expected answer targets covered: 9 of 9
- Average query embedding time: 25.39 ms
- Average retrieval time: 350.82 ms
- Unanswerable question top similarity score: 0.6301

Gemini evaluation could not be completed because the Gemini Free Tier daily embedding request quota was exceeded. Its 994 cached vectors cover only 34.5% of the structure corpus, so its partial cache is not a fair basis for a full-corpus retrieval comparison.

BGE Base is selected for the current local evaluation because it provides full corpus coverage without depending on the exhausted API quota. This is an operational choice, not evidence that BGE has better retrieval quality than Gemini.

### Comparison of two local embedding models

Both models were evaluated using the same 10-question evaluation set (9 answerable and 1 unanswerable), the same 2,878 structure-aware chunks, and 768 dimensions. Both models achieved 100% cache coverage.

| Metric | BGE Base | Multilingual MPNet |
|---|---:|---:|
| Model | `local:BAAI/bge-base-en-v1.5` | `local:sentence-transformers/paraphrase-multilingual-mpnet-base-v2` |
| Dimensions | 768 | 768 |
| Cached chunks | 2,878 | 2,878 |
| Cache coverage | 100% | 100% |
| Estimated vector memory | 8.43 MiB | 8.43 MiB |
| Hit@5 | 0.778 (7/9) | 0.333 (3/9) |
| MRR | 0.556 | 0.333 |
| Average query embedding time | 27.18 ms | 44.63 ms |
| Average retrieval time | 360.97 ms | 386.05 ms |
| Unanswerable R06 top score | 0.6301 | 0.5442 |

BGE Base achieved higher Hit@5 and MRR and lower measured query embedding and retrieval latency in this evaluation. Both models had complete corpus coverage and the same estimated vector memory because they use the same number of dimensions and vectors.

BGE Base remains the selected model for the current CycloneReady prototype. Although Multilingual MPNet supports multilingual text, it performed less effectively on this particular evaluation set. Its multilingual capability should not be interpreted as evidence of better Tamil retrieval without further testing.

This is a small 10-question benchmark, not a statistically conclusive comparison or proof of universal model superiority. The single unanswerable question is also insufficient to establish a safe refusal threshold.

## Similarity scores and refusal threshold

The unanswerable question R06, asking for the current Adyar River water level, received a top similarity score of 0.6301 with BGE Base using both chunking strategies. With Multilingual MPNet and structure chunking, its top score was 0.5442.

These scores are only observations from one unanswerable test question. They are not enough to establish a safe production refusal threshold.

Some answerable questions also received high top scores but failed to retrieve their expected target in the top five:

- R01: BGE Base structure top score 0.7752, expected target not retrieved in the top five.
- R03: BGE Base top score 0.7307 with structure chunking and 0.7096 with fixed chunking; expected target not retrieved in the top five.

Therefore, a high similarity score does not guarantee that the retrieved content answers the question. A threshold based only on the top similarity score could allow irrelevant results through.

For the current prototype:

- Treat 0.6301 and 0.5442 as observed negative-example scores, not validated cutoffs.
- Do not use a similarity-only threshold as the sole answer/refusal decision.
- Require retrieved evidence to support the generated answer.
- Expand the evaluation set with more answerable and unanswerable questions before selecting a production threshold.

A future threshold should be calibrated against a larger labelled evaluation set, measuring both false acceptance of unanswerable questions and false rejection of answerable questions.

## Capacity projection

A 10x projection based on the current measured structure corpus:

| Metric | Current | At 10x |
|---|---:|---:|
| Unique chunks | 2,878 | 28,780 |
| Chunk tokens | 780,054 | 7,800,540 |
| BGE Base vector payload | 8.43 MiB | 84.32 MiB |

The projection assumes the same chunk size, embedding dimensions and float32 vector representation. It is a planning estimate, not a measured future database size.

Actual PostgreSQL storage will also include row overhead, indexes, metadata, document and page content, and other application tables.

## Capacity questions

1. **Embedding storage:** BGE Base requires approximately 8.43 MiB of raw vector payload for the current structure corpus. At 10x, this becomes approximately 84.32 MiB.
2. **PostgreSQL capacity:** The current local database occupies 32.65 MiB. The `documents`, `pages`, `chunks` and `embedding_cache` tables occupy approximately 0.32 MiB, 2.57 MiB, 5.05 MiB and 16.59 MiB respectively.
3. **Least certain estimate:** Future knowledge-base size, additional reviewed sources and the eventual original solution document are not yet finalized.
4. **At 10x corpus size:** Chunk count, token count and raw vector payload are projected to grow approximately 10x. Actual database usage may grow differently because of indexes, metadata and storage overhead.

## Planned project knowledge

CycloneReady will include an original solution document developed by the project team, covering:

- Cyclone preparedness and response.
- Urban flood preparedness and response.
- Realistic Tamil Nadu disaster scenarios.
- Evacuation and emergency planning.
- Community awareness and recovery recommendations.

This document has not yet been created or measured. Its storage, token count and chunk count are excluded from the current measurements.

## Limitations

- Token counts are based on the stored chunk token estimates; they are not a guarantee of exact tokenizer counts.
- Vector payload estimates assume 4 bytes per dimension.
- Database size and table sizes are local PostgreSQL measurements and may differ in production.
- Gemini's partial cache is not sufficient for a fair full-corpus retrieval comparison.
- The retrieval evaluation set contains only 10 questions, so its metrics are an initial benchmark rather than a comprehensive quality measurement.
- One unanswerable question is insufficient to establish a safe refusal threshold.
- Retrieval latency is measured in a local environment and may vary between runs.
- Historical cyclone observations alone do not represent the complete knowledge required for disaster preparedness and response.

## Additional stretch experiments

### English vs Tamil query retrieval

Compared the same R01 question in English and Tamil using
`local:BAAI/bge-base-en-v1.5` (768 dimensions), the structure chunk corpus,
and the same expected target: document `f-2fc4518a29c249c91d22`, page 34.

| Measurement | English | Tamil |
|---|---:|---:|
| Expected page rank in top 5 | Not found | Not found |
| Highest retrieved similarity | 0.7752 | 0.6771 |

Both query embeddings were generated in 163.23 ms total.

The English query produced a higher top similarity score, but neither query
retrieved the expected page. This is a single-question experiment, not a
general measurement of Tamil retrieval quality. The English-focused BGE model
may be less suitable for Tamil queries; a multilingual embedding model should
be evaluated before supporting Tamil retrieval in production.

### Cosine similarity calculation

Cosine similarity is:

`cosine(A, B) = (A · B) / (||A|| × ||B||)`

For two identical normalized vectors:

- A = [0.6, 0.8]
- B = [0.6, 0.8]
- Dot product = (0.6 × 0.6) + (0.8 × 0.8) = 1.0
- Magnitude of A = sqrt(0.6² + 0.8²) = 1.0
- Magnitude of B = 1.0
- Cosine similarity = 1.0 / (1.0 × 1.0) = **1.0**

The FakeEmbedder deterministically generates the same hash-based vector for
identical input text and normalizes it. Comparing that vector with itself
therefore returns a cosine similarity of 1.0. This does not imply that
different texts have a similarity of 1.0.
