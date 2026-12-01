"""Compare English and Tamil retrieval for the same question."""

import asyncio
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from cycloneready.config import get_settings
from cycloneready.db.models import Chunk, Document, EmbeddingCache
from cycloneready.ingest.embed import build_embedder, cosine

LOCAL_DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5433/app"  # pragma: allowlist secret

ENGLISH = "What are the three dimensions of flooding described in the NDMA guidelines?"
TAMIL = "NDMA வழிகாட்டுதல்களில் குறிப்பிடப்பட்டுள்ள வெள்ளத்தின் மூன்று பரிமாணங்கள் யாவை?"

EXPECTED_DOCUMENT = "f-2fc4518a29c249c91d22"
EXPECTED_PAGE = 34
MODEL = "local:BAAI/bge-base-en-v1.5"
STRATEGY = "structure"


async def main() -> None:
    """Compare retrieval results for English and Tamil queries."""

    settings = get_settings()
    engine = create_async_engine(LOCAL_DATABASE_URL, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    embedder = None

    try:
        embedder = build_embedder(settings, model=MODEL)

        if embedder is None:
            raise RuntimeError("Could not initialize the local embedding model.")

        async with session_factory() as session:
            statement = (
                select(
                    Chunk.page_no,
                    Chunk.page_end,
                    Document.external_id,
                    EmbeddingCache.vector,
                )
                .join(Document, Chunk.document_id == Document.id)
                .join(
                    EmbeddingCache,
                    (Chunk.sha256 == EmbeddingCache.sha256)
                    & (EmbeddingCache.model == embedder.model)
                    & (EmbeddingCache.dims == embedder.dims),
                )
                .where(
                    Chunk.strategy == STRATEGY,
                    Chunk.parent_id.is_(None),
                )
            )
            rows = (await session.execute(statement)).all()

        if not rows:
            raise RuntimeError("No cached structure vectors found.")

        print("CYCLONEREADY — ENGLISH VS TAMIL QUERY")
        print("--------------------------------------")
        print(f"Model: {embedder.model}")
        print(f"Dimensions: {embedder.dims}")
        print(f"Chunk strategy: {STRATEGY}")
        print(f"Cached chunk rows: {len(rows)}")
        print(f"Expected target: {EXPECTED_DOCUMENT}, page {EXPECTED_PAGE}")

        query_started = time.perf_counter()
        query_vectors = await embedder.embed([ENGLISH, TAMIL], query=True)
        elapsed = (time.perf_counter() - query_started) * 1000

        if len(query_vectors) != 2:
            raise RuntimeError("Expected two query vectors.")

        for language, query_vector in zip(
            ("English", "Tamil"),
            query_vectors,
            strict=True,
        ):
            ranked = sorted(
                (
                    {
                        "document": row.external_id,
                        "page_no": row.page_no,
                        "page_end": row.page_end,
                        "score": cosine(query_vector, list(row.vector)),
                    }
                    for row in rows
                ),
                key=lambda item: item["score"],
                reverse=True,
            )[:5]

            relevant_rank = next(
                (
                    rank
                    for rank, item in enumerate(ranked, start=1)
                    if item["document"] == EXPECTED_DOCUMENT
                    and item["page_no"] <= EXPECTED_PAGE <= item["page_end"]
                ),
                None,
            )

            print(f"\n{language} query")
            print(f"Expected page rank: {relevant_rank}")
            print("Top 5 results:")

            for rank, item in enumerate(ranked, start=1):
                print(
                    f"{rank}. document={item['document']} "
                    f"pages={item['page_no']}-{item['page_end']} "
                    f"score={item['score']:.4f}"
                )

        print(f"\nBoth query embeddings generated in {elapsed:.2f} ms.")

    finally:
        if embedder is not None and hasattr(embedder, "aclose"):
            await embedder.aclose()

        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
