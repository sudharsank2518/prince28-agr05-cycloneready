# CycloneReady Ingestion Report

- Generated at (UTC): 2026-11-30T06:37:56.736736+00:00
- Database source: configured application database
- Report mode: read-only

## Ingestion Summary

| Metric | Measured value |
|---|---:|
| Total ingestion items | 11 |
| Queued | 0 |
| Processing | 0 |
| Completed | 7 |
| Dead-letter | 4 |
| Total worker attempts | 27 |
| Pages recorded on ingestion items | 6221 |

## Job History

| Job ID | Created at (UTC) | Requested | Actual items |
|---|---|---:|---:|
| `6a980c287e37411ea13e80a1ba7cb601` | 2026-11-27 18:07:06.499417+00:00 | 10 | 10 |
| `8b7b67bfb9fb47c28a8db3c2db3c841e` | 2026-11-29 17:33:09.446726+00:00 | 1 | 1 |

## Saved Document Inventory

**Total saved documents: 60**

| Document type | Count |
|---|---:|
| cyclone_csv | 1 |
| pdf | 9 |
| record | 50 |

## Database Content Metrics

| Metric | Count |
|---|---:|
| Saved pages | 6769 |
| Cyclone observations | 175595 |

## Dead-Letter Items

| Item ID | Document | Attempts | Error |
|---:|---|---:|---|
| 1 | IBTrACS Storm Tracks within 2000 km of India | 3 | No error detail recorded |
| 6 | Cyclone Warning in India: Standard Operation Procedure | 3 | All configured providers failed. gemini circuit is open; groq: groq failed after 2 attempts: groq returned HTTP 429: {"error":{"message":"Rate limit reached for model `openai/gpt-oss-20b` in organization `org_01m892zq2yea89yk6w504fsyj8` service tier  |
| 7 | National Disaster Management Guidelines: Management of Cyclones | 3 | All configured providers failed. gemini circuit is open; groq: groq failed after 2 attempts: groq returned HTTP 429: {"error":{"message":"Rate limit reached for model `openai/gpt-oss-20b` in organization `org_01m892zq2yea89yk6w504fsyj8` service tier  |
| 10 | Training Module on Urban Risk Mitigation | 3 | Worker job timed out or was cancelled. |

## Interpretation and Limitations

- Queue item status and saved-document status are separate measurements.
- A dead-letter item does not automatically mean its document is absent.
- Some documents may already exist in the database even when a queue item is marked dead.
- Worker attempts include retries and should not be interpreted as unique documents.
- Page counts recorded on ingestion items may differ from the total saved page count.
- These measurements represent the database at the report generation time.

## What I learnt

- Redis queues allow document ingestion to run asynchronously, separately from API requests.
- Retry limits and dead-letter handling help prevent endless retries when providers fail or hit rate limits.
- Queue status and database storage must be checked separately because a failed queue item does not necessarily mean the document is missing.

## Worker Crash-Recovery Verification

**Verification date:** 2026-11-30

- Test job: day10-worker-recovery-proof-4
- Initial worker started attempt 1 and was forcefully terminated during execution.
- Redis DB 1 still contained the queued job after termination.
- A replacement worker recovered the job on attempt 2.
- Final result: completed successfully.

Observed output:

PROBE_STARTED marker=day10-worker-recovery-proof-4 attempt=2
PROBE_COMPLETED marker=day10-worker-recovery-proof-4 attempt=2

This isolated test used Redis DB 1 and did not modify the production queue or application database.
