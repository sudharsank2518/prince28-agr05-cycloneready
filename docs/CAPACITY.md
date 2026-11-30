# CycloneReady Capacity Estimate

## Current measured corpus

Database measurements captured on 30 November 2026 from the configured Neon PostgreSQL database.

| Document type | Documents | Pages | Extracted characters |
|---|---:|---:|---:|
| PDF | 9 | 1,368 | 2,871,500 |
| Cyclone CSV | 1 | 5,401 | 15,949,174 |
| Records | 50 | 0 | 0 |
| **Total** | **60** | **6,769** | **18,820,674** |

### PDF capacity estimates

- PDF documents ingested: 9
- PDF pages: 1,368
- Extracted PDF characters: 2,871,500
- Approximate PDF tokens: 717,875 (characters divided by four)
- Approximate 500-token chunks: 1,436 (before overlap)

These token and chunk counts are estimates, not exact tokenizer measurements.

### Local raw-file storage

Measured using `du -sh` on 30 November 2026:

| Directory | Disk usage |
|---|---:|
| `data/additional_pdfs` | 46 MB |
| `data/manual_pdfs` | 52 MB |
| `data/raw` | 16 MB |
| **Total** | **Approximately 114 MB** |

The local data directory contains 10 reference PDFs, but only 9 are currently represented as PDF documents in the database. `NDMA_Nuclear_Radiological_Emergencies.pdf` is present locally but is not included in the database measurements.

## Planned project knowledge

CycloneReady will include an original solution document developed by the project team.

- Cyclone preparedness and response.
- Urban flood preparedness and response.
- Realistic Tamil Nadu disaster scenarios.
- Evacuation and emergency planning.
- Community awareness and recovery recommendations.

The document has not yet been created or measured. Its storage, token count and chunk count are not included in current measurements.

## Capacity estimates

A full capacity estimate will be prepared after the original solution document and any additional reviewed datasets are available.

- Measure actual text using the selected tokenizer.
- Estimate chunks using the chosen chunk size and overlap.
- Measure embedding storage using the selected embedding model.
- Measure PostgreSQL and vector-index storage using the actual database.

## Capacity questions

1. Embedding cost: Not calculated. Choose an embedding provider and use its published pricing with the measured token count.
2. PostgreSQL capacity: Not fully verified. Measure actual text, metadata and vector storage against the database plan limits.
3. Least certain estimate: Future knowledge-base size and token count. The original solution document and additional evidence sources have not yet been finalized.
4. At 10x corpus size: Text storage and embedding requirements may grow approximately 10x. Actual database usage may be higher due to metadata, indexes and chunk overlap.

## Limitations

- Token counts are approximate, using extracted characters divided by four.
- Local raw-file storage and database storage are different measurements.
- The database contains 9 PDFs, while 10 reference PDFs are present locally.
- The current measurements do not include the future solution document.
- No embedding provider, vector dimension or database storage cost is assumed.
- Historical cyclone observations alone do not represent the complete knowledge required for disaster preparedness and response.
