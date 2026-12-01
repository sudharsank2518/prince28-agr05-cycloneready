"""Generate and cache embeddings for the local PDF corpus."""

import argparse
import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from cycloneready.config import get_settings
from cycloneready.ingest.embed import (
    TokenPace,
    build_embedder,
    cache_counts,
    embed_chunks,
)

LOCAL_DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5433/app"  # pragma: allowlist secret -- local Docker DB only  # noqa: E501


async def main(
    limit: int = 0,
    model: str | None = None,
    strategy: str | None = None,
) -> None:
    settings = get_settings()
    strategy = strategy or settings.chunk_strategy

    if strategy not in {"fixed", "structure"}:
        raise ValueError("Unsupported chunk strategy.")

    # Always use local Docker PostgreSQL. Never use settings.database_url here.
    engine = create_async_engine(LOCAL_DATABASE_URL, pool_pre_ping=True)
    Session = async_sessionmaker(engine, expire_on_commit=False)

    embedder = build_embedder(settings, model=model) if model else build_embedder(settings)

    if embedder is None:
        await engine.dispose()
        raise RuntimeError(
            "No embedding API key configured. Check EMBED_API_KEY or GEMINI_API_KEY."
        )

    print("Embedding configuration")
    print("-----------------------")
    print("Database: localhost:5433/app")
    print(f"Model: {embedder.model}")
    print(f"Dimensions: {embedder.dims}")
    print(f"Strategy: {strategy}")
    print(f"Batch size: {settings.embed_batch}")
    print(f"Token limit/minute: {settings.embed_tpm}")
    print(f"Limit: {limit if limit > 0 else 'all missing chunks'}")

    try:
        async with Session() as session:
            total, cached, missing = await cache_counts(session, embedder, strategy)

            print("\nBefore embedding")
            print(f"Total unique chunks: {total}")
            print(f"Already cached: {cached}")
            print(f"Missing: {missing}")

            if missing == 0:
                print("\nNothing to embed.")
                return

            pace = None if embedder.model.startswith("local:") else TokenPace(settings.embed_tpm)

            def report(embedded: int, tokens: int, batches: int) -> None:
                print(
                    f"Progress: {embedded} new vectors | "
                    f"{tokens} estimated tokens | {batches} batches"
                )

            result = await embed_chunks(
                session,
                embedder,
                strategy,
                batch=settings.embed_batch,
                pace=pace,
                limit=limit,
                progress=report,
            )

            total, cached, missing = await cache_counts(session, embedder, strategy)

            print("\nEmbedding result")
            print("----------------")
            print(f"New vectors inserted: {result['embedded']}")
            print(f"Estimated tokens processed: {result['tokens']}")
            print(f"Batches processed: {result['batches']}")
            print(f"Total unique chunks: {total}")
            print(f"Cached vectors: {cached}")
            print(f"Still missing: {missing}")

    finally:
        close = getattr(embedder, "aclose", None)
        if close is not None:
            await close()
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--model",
        default=None,
        help="Optional model override, e.g. local:BAAI/bge-base-en-v1.5.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Maximum number of missing chunks to embed; 0 means all.",
    )
    parser.add_argument(
        "--strategy",
        choices=["fixed", "structure"],
        default=None,
        help="Chunking strategy to embed.",
    )
    args = parser.parse_args()

    asyncio.run(main(args.limit, args.model, args.strategy))
