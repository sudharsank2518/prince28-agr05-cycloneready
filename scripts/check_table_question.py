"""Inspect persisted chunks for a real flood-forecasting table question."""

import asyncio

from sqlalchemy import select

from cycloneready.config import get_settings
from cycloneready.db.models import Chunk, Document
from cycloneready.db.session import make_engine, make_sessionmaker

LOCAL_DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5433/app"  # pragma: allowlist secret

QUESTION = "How many flood-forecasting stations are listed for the Ganga and its tributaries?"
EXPECTED_ANSWER = "87"
DOCUMENT_TITLE = "NDMA_Management_of_Floods"
TABLE_PAGE = 70
RIVER_ROW_MARKERS = (
    "Ganga and its tributaries",
    "Brahmaputra",
    "Barak and its tributaries",
    "Eastern rivers",
    "Mahanadi basin",
    "Godavari basin",
    "Krishna basin",
    "West flowing rivers",
    "Pennar",
)


async def main() -> None:
    settings = get_settings()
    engine = make_engine(settings.model_copy(update={"database_url": LOCAL_DATABASE_URL}))
    sessionmaker = make_sessionmaker(engine)

    try:
        async with sessionmaker() as session:
            document = await session.scalar(
                select(Document).where(Document.title == DOCUMENT_TITLE)
            )
            if document is None:
                raise RuntimeError(f"{DOCUMENT_TITLE} was not found.")

            print(f"Question: {QUESTION}")
            print(f"Expected answer from source table: {EXPECTED_ANSWER}")
            print(f"Document: {document.title} | Page: {TABLE_PAGE}")
            print("Database: local Docker persisted chunks")

            for strategy in ("fixed", "structure"):
                result = await session.execute(
                    select(Chunk)
                    .where(
                        Chunk.document_id == document.id,
                        Chunk.strategy == strategy,
                        Chunk.page_no <= TABLE_PAGE,
                        Chunk.page_end >= TABLE_PAGE,
                    )
                    .order_by(Chunk.ordinal)
                )
                chunks = list(result.scalars())

                print(f"\n{'=' * 65}")
                print(
                    f"{strategy.upper()} — {len(chunks)} persisted chunks overlap page {TABLE_PAGE}"
                )

                if not chunks:
                    print("No persisted chunks found for this page.")
                    continue

                target_chunks = [
                    chunk for chunk in chunks if "Ganga and its tributaries" in chunk.text
                ]
                river_table_chunks = [
                    chunk
                    for chunk in chunks
                    if any(marker in chunk.text for marker in RIVER_ROW_MARKERS)
                ]
                missing_header = [
                    chunk for chunk in river_table_chunks if "River System" not in chunk.text
                ]

                print(f"Chunks containing the Ganga target row: {len(target_chunks)}")
                print(
                    "Ganga target-row chunks missing header: "
                    f"{sum('River System' not in chunk.text for chunk in target_chunks)}"
                    f"/{len(target_chunks)}"
                )
                print(f"Chunks containing river-basin table rows: {len(river_table_chunks)}")
                print(
                    "River-basin table chunks missing 'River System' header: "
                    f"{len(missing_header)}/{len(river_table_chunks)}"
                )
                if river_table_chunks:
                    print(
                        "Header-absence rate across river-basin table chunks: "
                        f"{len(missing_header) / len(river_table_chunks) * 100:.1f}%"
                    )

                print("\nPAGE-OVERLAP SPOT SAMPLE")
                for number, chunk in enumerate(chunks, start=1):
                    has_header = "River System" in chunk.text
                    has_row = "Ganga and its tributaries" in chunk.text
                    has_answer = EXPECTED_ANSWER in chunk.text
                    print(
                        f"\n[{strategy.upper()}-{number}] "
                        f"ordinal={chunk.ordinal}, kind={chunk.kind}, "
                        f"pages={chunk.page_no}-{chunk.page_end}, "
                        f"tokens={chunk.tokens}"
                    )
                    print(
                        f"Header={has_header}; target row={has_row}; "
                        f"answer {EXPECTED_ANSWER}={has_answer}"
                    )
                    print(chunk.text)

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
