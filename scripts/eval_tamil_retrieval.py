"""Compare English and Tamil retrieval using cached local embedding models."""

import argparse
import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from cycloneready.config import get_settings
from cycloneready.db.models import Chunk, Document, EmbeddingCache
from cycloneready.ingest.embed import build_embedder, cosine

LOCAL_DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5433/app"

QUESTIONS = {
    "ENGLISH": "What are the three dimensions of flooding described in the NDMA guidelines?",
    "TAMIL": ("NDMA வழிகாட்டுதல்களில் விவரிக்கப்பட்டுள்ள வெள்ளத்தின் மூன்று பரிமாணங்கள் யாவை?"),
}

EXPECTED_DOCUMENT = "f-2fc4518a29c249c91d22"
EXPECTED_PAGE = 34

MODELS = [
    "local:BAAI/bge-base-en-v1.5",
    "local:sentence-transformers/paraphrase-multilingual-mpnet-base-v2",
]


async def evaluate_model(model_name: str, strategy: str) -> None:
    """Compare both language queries against one model's cached corpus."""

    print(f"\n{'=' * 65}")
    print(f"MODEL: {model_name}")
    print("=" * 65)

    engine = create_async_engine(LOCAL_DATABASE_URL, pool_pre_ping=True)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    embedder = None

    try:
        embedder = build_embedder(get_settings(), model=model_name)

        if embedder is None:
            print("SKIPPED: Could not build embedding provider.")
            return

        async with Session() as session:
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
                    Chunk.strategy == strategy,
                    Chunk.parent_id.is_(None),
                )
            )
            rows = (await session.execute(statement)).all()

        if not rows:
            print("SKIPPED: No cached vectors found.")
            return

        print(f"Model: {embedder.model}")
        print(f"Dimensions: {embedder.dims}")
        print(f"Joined chunk rows loaded: {len(rows)}")

        query_names = list(QUESTIONS)
        query_texts = list(QUESTIONS.values())
        query_vectors = await embedder.embed(query_texts, query=True)

        if len(query_vectors) != len(query_texts):
            raise RuntimeError("Query embedding count does not match.")

        for language, question, query_vector in zip(
            query_names,
            query_texts,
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
            )

            target_rank = next(
                (
                    rank
                    for rank, item in enumerate(ranked, start=1)
                    if item["document"] == EXPECTED_DOCUMENT
                    and item["page_no"] <= EXPECTED_PAGE <= item["page_end"]
                ),
                None,
            )

            print(f"\n{language} QUERY")
            print(question)
            print(f"Target rank: {target_rank}")
            print(f"Hit@5: {target_rank is not None and target_rank <= 5}")
            print(f"Target document: {EXPECTED_DOCUMENT}")
            print(f"Target page: {EXPECTED_PAGE}")
            print("\nTop 5:")
            for rank, item in enumerate(ranked[:5], start=1):
                print(
                    f"{rank}. document={item['document']} "
                    f"pages={item['page_no']}-{item['page_end']} "
                    f"score={item['score']:.4f}"
                )

    except Exception as exc:
        print(f"EVALUATION FAILED: {type(exc).__name__}: {exc}")
        raise

    finally:
        if embedder is not None:
            close = getattr(embedder, "aclose", None)
            if close is not None:
                await close()

        await engine.dispose()


async def main(strategy: str) -> None:
    print("CYCLONEREADY — ENGLISH/TAMIL RETRIEVAL COMPARISON")
    print("------------------------------------------------")
    print(f"Chunk strategy: {strategy}")
    print(f"Expected target: {EXPECTED_DOCUMENT}, page {EXPECTED_PAGE}")

    for model in MODELS:
        await evaluate_model(model, strategy)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--strategy",
        choices=["fixed", "structure"],
        default="structure",
    )
    args = parser.parse_args()

    asyncio.run(main(args.strategy))
