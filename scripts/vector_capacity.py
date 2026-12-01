"""Measure CycloneReady chunk and embedding capacity in local PostgreSQL."""

import argparse
import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5433/app"  # pragma: allowlist secret -- local Docker DB only  # noqa: E501


async def main() -> None:
    parser = argparse.ArgumentParser(description="Measure local CycloneReady vector capacity.")
    parser.add_argument(
        "--strategy",
        default="structure",
        help="Chunk strategy to measure (default: structure).",
    )
    parser.add_argument(
        "--scale",
        type=float,
        default=10.0,
        help="Projected corpus growth multiplier (default: 10).",
    )
    args = parser.parse_args()

    if args.scale <= 0:
        parser.error("--scale must be greater than zero")

    engine = create_async_engine(DATABASE_URL)

    try:
        async with engine.connect() as connection:
            print("CYCLONEREADY — VECTOR CAPACITY REPORT")
            print("--------------------------------------")
            print(f"Chunk strategy: {args.strategy}")
            print(f"Projection scale: {args.scale:g}x")

            database_size = await connection.scalar(
                text("SELECT pg_database_size(current_database())")
            )

            print(f"\nDatabase size: {database_size / (1024**2):.2f} MiB")

            counts = {}
            for table in ("documents", "pages"):
                counts[table] = await connection.scalar(text(f"SELECT COUNT(*) FROM {table}"))

            print("\nCORPUS")
            print("------")
            print(f"Documents: {counts['documents']:,}")
            print(f"Pages: {counts['pages']:,}")

            chunk_result = await connection.execute(
                text(
                    """
                    SELECT
                        COUNT(*) AS rows,
                        COUNT(DISTINCT sha256) AS unique_chunks,
                        COALESCE(SUM(tokens), 0) AS total_tokens,
                        COALESCE(AVG(tokens), 0) AS average_tokens,
                        COALESCE(MAX(tokens), 0) AS largest_chunk
                    FROM chunks
                    WHERE strategy = :strategy
                      AND parent_id IS NULL
                    """
                ),
                {"strategy": args.strategy},
            )
            chunks = chunk_result.mappings().one()

            unique_chunks = chunks["unique_chunks"]
            total_tokens = chunks["total_tokens"]

            print("\nCHUNKS")
            print("------")
            print(f"Chunk rows: {chunks['rows']:,}")
            print(f"Unique chunks (by SHA-256): {unique_chunks:,}")
            print(f"Total chunk tokens: {total_tokens:,}")
            print(f"Average tokens per chunk: {chunks['average_tokens']:.1f}")
            print(f"Largest chunk: {chunks['largest_chunk']:,} tokens")

            embedding_result = await connection.execute(
                text(
                    """
                    SELECT model, dims, COUNT(*) AS vectors
                    FROM embedding_cache
                    GROUP BY model, dims
                    ORDER BY model, dims
                    """
                )
            )
            embeddings = embedding_result.mappings().all()

            print("\nEMBEDDING CACHE")
            print("---------------")

            if not embeddings:
                print("No cached embeddings found.")
            else:
                for item in embeddings:
                    vector_bytes = item["vectors"] * item["dims"] * 4
                    coverage = item["vectors"] / unique_chunks * 100 if unique_chunks else 0
                    print(f"Model: {item['model']}")
                    print(f"Dimensions: {item['dims']}")
                    print(f"Cached vectors: {item['vectors']:,}")
                    print(f"Coverage: {coverage:.1f}%")
                    print(f"Estimated vector payload: {vector_bytes / (1024**2):.2f} MiB")
                    print()

            print("PROJECTED CAPACITY")
            print("------------------")
            projected_chunks = round(unique_chunks * args.scale)
            projected_tokens = round(total_tokens * args.scale)

            print(f"Projected chunks: {projected_chunks:,}")
            print(f"Projected chunk tokens: {projected_tokens:,}")

            for item in embeddings:
                current_bytes = item["vectors"] * item["dims"] * 4
                projected_bytes = current_bytes * args.scale
                print(
                    f"{item['model']} ({item['dims']} dims): "
                    f"{projected_bytes / (1024**2):.2f} MiB "
                    f"estimated vector payload at {args.scale:g}x"
                )

            print("\nPOSTGRESQL TABLE SIZES")
            print("----------------------")
            for table in (
                "documents",
                "pages",
                "chunks",
                "embedding_cache",
            ):
                size = await connection.scalar(
                    text(
                        """
                        SELECT COALESCE(
                            pg_total_relation_size(to_regclass(:table_name)),
                            0
                        )
                        """
                    ),
                    {"table_name": table},
                )
                print(f"{table}: {size / (1024**2):.2f} MiB")

            print("\nNote: Vector payload estimates use dimensions × 4 bytes per float32 value.")
            print(
                "PostgreSQL table sizes include storage overhead and indexes; "
                "the estimates are not interchangeable."
            )

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
