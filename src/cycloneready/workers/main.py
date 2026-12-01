"""ARQ worker startup and configuration."""

import logging

from arq.connections import RedisSettings

from cycloneready.config import get_settings
from cycloneready.db.ingest_jobs import recover_unfinished_items
from cycloneready.db.session import make_engine, make_sessionmaker
from cycloneready.ingest.embed import TokenPace, build_embedder
from cycloneready.llm import create_llm_gateway
from cycloneready.llm.recorder import create_llm_recorder
from cycloneready.workers.ingest import ingest_document

logger = logging.getLogger("cycloneready.worker")


async def startup(ctx: dict) -> None:
    """Initialize database, LLM, embeddings, and unfinished jobs."""

    settings = get_settings()

    engine = make_engine(settings)
    sessionmaker = make_sessionmaker(engine)

    recorder = create_llm_recorder(sessionmaker)
    gateway = create_llm_gateway(settings, recorder=recorder)
    embedder = build_embedder(settings)

    if embedder is None:
        await engine.dispose()
        raise RuntimeError(
            "Embedding is not configured. Set EMBED_API_KEY or GEMINI_API_KEY, "
            "or configure EMBED_MODEL with a local model."
        )

    pace = None if embedder.model.startswith("local:") else TokenPace(settings.embed_tpm)

    ctx["settings"] = settings
    ctx["engine"] = engine
    ctx["sessionmaker"] = sessionmaker
    ctx["gateway"] = gateway
    ctx["embedder"] = embedder
    ctx["embed_pace"] = pace

    recovered = await recover_unfinished_items(sessionmaker, settings)

    logger.info(
        "Worker started. Embedding model: %s. Recovered %s unfinished items.",
        embedder.model,
        recovered,
    )


async def shutdown(ctx: dict) -> None:
    """Close embedding and database connections."""

    embedder = ctx.get("embedder")

    if embedder is not None and hasattr(embedder, "aclose"):
        await embedder.aclose()

    engine = ctx.get("engine")

    if engine is not None:
        await engine.dispose()

    logger.info("Worker shut down.")


class WorkerSettings:
    """ARQ worker configuration."""

    functions = [ingest_document]
    on_startup = startup
    on_shutdown = shutdown

    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)

    max_jobs = get_settings().ingest_concurrency
    job_timeout = get_settings().ingest_job_timeout
    max_tries = get_settings().ingest_max_tries
