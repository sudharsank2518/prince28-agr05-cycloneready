"""Generate a read-only Markdown report of CycloneReady ingestion."""

import asyncio
import re
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select

from cycloneready.config import get_settings
from cycloneready.db.models import (
    CycloneObservation,
    Document,
    IngestItem,
    IngestJob,
    Page,
)
from cycloneready.db.session import make_engine, make_sessionmaker

OUTPUT = Path("docs/INGEST_REPORT.md")
STATUSES = ("queued", "processing", "completed", "dead")


async def collect_report_data(session):
    """Read ingestion and document metrics without modifying the database."""

    status_result = await session.execute(
        select(IngestItem.status, func.count(IngestItem.id)).group_by(IngestItem.status)
    )
    status_counts = dict(status_result.all())

    jobs_result = await session.execute(select(IngestJob).order_by(IngestJob.created_at))
    jobs = jobs_result.scalars().all()

    items_result = await session.execute(
        select(IngestItem).order_by(IngestItem.job_id, IngestItem.id)
    )
    items = items_result.scalars().all()

    document_result = await session.execute(
        select(Document.doc_type, func.count(Document.id))
        .group_by(Document.doc_type)
        .order_by(Document.doc_type)
    )
    document_counts = dict(document_result.all())

    document_total = await session.scalar(select(func.count(Document.id)))
    page_total = await session.scalar(select(func.count(Page.id)))
    observation_total = await session.scalar(select(func.count(CycloneObservation.id)))

    return {
        "status_counts": status_counts,
        "jobs": jobs,
        "items": items,
        "document_counts": document_counts,
        "document_total": document_total or 0,
        "page_total": page_total or 0,
        "observation_total": observation_total or 0,
    }


def preserve_learning_section():
    """Keep the existing What I learnt section when regenerating."""

    if not OUTPUT.exists():
        return (
            "## What I learnt\n\n"
            "- Add your first personal learning point here.\n"
            "- Add your second personal learning point here.\n"
            "- Add your third personal learning point here.\n"
        )

    existing = OUTPUT.read_text(encoding="utf-8")
    match = re.search(
        r"^## What I learnt\s*\n.*?(?=^## |\Z)",
        existing,
        flags=re.MULTILINE | re.DOTALL,
    )
    if match:
        return match.group(0).rstrip() + "\n"

    return (
        "## What I learnt\n\n"
        "- Add your first personal learning point here.\n"
        "- Add your second personal learning point here.\n"
        "- Add your third personal learning point here.\n"
    )


def build_report(data, generated_at):
    """Build the Markdown report from measured database values."""

    statuses = data["status_counts"]
    total_items = sum(statuses.values())

    completed = statuses.get("completed", 0)
    dead = statuses.get("dead", 0)
    queued = statuses.get("queued", 0)
    processing = statuses.get("processing", 0)

    total_attempts = sum(item.attempts or 0 for item in data["items"])
    processed_pages = sum(item.pages or 0 for item in data["items"])

    lines = [
        "# CycloneReady Ingestion Report",
        "",
        f"- Generated at (UTC): {generated_at.isoformat()}",
        "- Database source: configured application database",
        "- Report mode: read-only",
        "",
        "## Ingestion Summary",
        "",
        "| Metric | Measured value |",
        "|---|---:|",
        f"| Total ingestion items | {total_items} |",
        f"| Queued | {queued} |",
        f"| Processing | {processing} |",
        f"| Completed | {completed} |",
        f"| Dead-letter | {dead} |",
        f"| Total worker attempts | {total_attempts} |",
        f"| Pages recorded on ingestion items | {processed_pages} |",
        "",
        "## Job History",
        "",
        "| Job ID | Created at (UTC) | Requested | Actual items |",
        "|---|---|---:|---:|",
    ]

    items_by_job = {}
    for item in data["items"]:
        items_by_job.setdefault(item.job_id, []).append(item)

    if data["jobs"]:
        for job in data["jobs"]:
            job_items = items_by_job.get(job.id, [])
            lines.append(f"| `{job.id}` | {job.created_at} | {job.requested} | {len(job_items)} |")
    else:
        lines.append("| No jobs found | - | 0 | 0 |")

    lines.extend(
        [
            "",
            "## Saved Document Inventory",
            "",
            f"**Total saved documents: {data['document_total']}**",
            "",
            "| Document type | Count |",
            "|---|---:|",
        ]
    )

    for doc_type, count in data["document_counts"].items():
        lines.append(f"| {doc_type} | {count} |")

    lines.extend(
        [
            "",
            "## Database Content Metrics",
            "",
            "| Metric | Count |",
            "|---|---:|",
            f"| Saved pages | {data['page_total']} |",
            f"| Cyclone observations | {data['observation_total']} |",
            "",
            "## Dead-Letter Items",
            "",
        ]
    )

    dead_items = [item for item in data["items"] if item.status == "dead"]

    if dead_items:
        lines.extend(
            [
                "| Item ID | Document | Attempts | Error |",
                "|---:|---|---:|---|",
            ]
        )
        for item in dead_items:
            record = item.record or {}
            title = str(record.get("title", "Untitled document"))
            error = (item.error or "No error detail recorded").replace("|", "/")
            error = error.replace("\n", " ")[:250]
            title = title.replace("|", "/").replace("\n", " ")
            lines.append(f"| {item.id} | {title} | {item.attempts} | {error} |")
    else:
        lines.append("No dead-letter items were recorded.")

    lines.extend(
        [
            "",
            "## Interpretation and Limitations",
            "",
            "- Queue item status and saved-document status are separate measurements.",
            "- A dead-letter item does not automatically mean its document is absent.",
            "- Some documents may already exist in the database "
            "even when a queue item is marked dead.",
            "- Worker attempts include retries and should not be interpreted as unique documents.",
            "- Page counts recorded on ingestion items may differ from the total saved page count.",
            "- These measurements represent the database at the report generation time.",
            "",
            preserve_learning_section().rstrip(),
            "",
        ]
    )

    return "\n".join(lines)


async def main():
    settings = get_settings()
    engine = make_engine(settings)
    sessionmaker = make_sessionmaker(engine)

    try:
        async with sessionmaker() as session:
            data = await collect_report_data(session)

        generated_at = datetime.now(UTC)
        report = build_report(data, generated_at)

        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(report, encoding="utf-8")

        print(f"Ingestion report generated: {OUTPUT}")
        print(f"Total jobs: {len(data['jobs'])}")
        print(f"Total ingestion items: {len(data['items'])}")
        print(f"Saved documents: {data['document_total']}")
        print(f"Saved pages: {data['page_total']}")
        print(f"Cyclone observations: {data['observation_total']}")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
