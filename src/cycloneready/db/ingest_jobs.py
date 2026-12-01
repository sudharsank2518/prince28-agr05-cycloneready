"""Database helpers for background ingestion jobs."""

from arq.constants import (
    in_progress_key_prefix,
    job_key_prefix,
    result_key_prefix,
    retry_key_prefix,
)
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from cycloneready.config import Settings
from cycloneready.db.models import IngestItem
from cycloneready.workers.queue import enqueue_ingest_item, get_redis_pool


async def recover_unfinished_items(
    sessionmaker: async_sessionmaker,
    settings: Settings,
) -> int:
    """Requeue unfinished items after a worker restart."""

    async with sessionmaker() as session:
        # Items that exhausted their retry allowance become dead letters.
        await session.execute(
            update(IngestItem)
            .where(
                IngestItem.status.in_(["processing", "queued"]),
                IngestItem.attempts >= settings.ingest_max_tries,
            )
            .values(status="dead")
        )

        # Capture interrupted items before changing their status.
        result = await session.execute(
            select(IngestItem.id).where(IngestItem.status == "processing")
        )
        interrupted_ids = set(result.scalars().all())

        # A worker may have been killed while processing an item.
        await session.execute(
            update(IngestItem).where(IngestItem.status == "processing").values(status="queued")
        )

        await session.commit()

        result = await session.execute(
            select(IngestItem.id).where(
                IngestItem.status == "queued",
                IngestItem.attempts < settings.ingest_max_tries,
            )
        )
        item_ids = list(result.scalars().all())

    if not item_ids:
        return 0

    pool = await get_redis_pool()
    enqueued_count = 0

    try:
        for item_id in item_ids:
            job_id = f"ingest:{item_id}"

            if item_id in interrupted_ids:
                # Remove only stale ARQ keys belonging to the interrupted job.
                await pool.delete(
                    f"{job_key_prefix}{job_id}",
                    f"{result_key_prefix}{job_id}",
                    f"{in_progress_key_prefix}{job_id}",
                    f"{retry_key_prefix}{job_id}",
                )

            job = await enqueue_ingest_item(pool, item_id)

            if job is not None:
                enqueued_count += 1

    finally:
        await pool.aclose()

    return enqueued_count
