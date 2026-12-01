"""Generate searchable chunks for locally copied PDF documents."""

import asyncio

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from cycloneready.config import get_settings
from cycloneready.db.models import Chunk, Document
from cycloneready.ingest.chunk import chunk_document
from cycloneready.ingest.parse import ParsedDoc, ParsedPage

LOCAL_DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5433/app"  # pragma: allowlist secret -- local Docker DB only  # noqa: E501


async def main(strategy: str | None = None) -> None:
    settings = get_settings()
    strategy = strategy or settings.chunk_strategy

    if strategy not in {"fixed", "structure"}:
        raise ValueError("Unsupported chunk strategy.")

    engine = create_async_engine(LOCAL_DATABASE_URL, pool_pre_ping=True)
    Session = async_sessionmaker(engine, expire_on_commit=False)

    total_documents = 0
    skipped_documents = 0
    total_chunks = 0

    try:
        async with Session() as session, session.begin():
            result = await session.execute(
                select(Document)
                .where(Document.doc_type == "pdf")
                .options(selectinload(Document.pages))
                .order_by(Document.external_id)
            )
            documents = list(result.scalars().unique())

            print(f"Local PDF documents found: {len(documents)}")
            print(f"Strategy: {strategy}")
            print(f"Chunk size: {settings.chunk_tokens} tokens")
            print(f"Overlap: {settings.chunk_overlap} tokens\n")

            for document in documents:
                existing = await session.scalar(
                    select(func.count(Chunk.id)).where(
                        Chunk.document_id == document.id,
                        Chunk.strategy == strategy,
                    )
                )

                if existing:
                    print(f"Skipping {document.external_id}: {existing} chunks already exist")
                    skipped_documents += 1
                    continue

                pages = sorted(document.pages, key=lambda page: page.page_no)

                parsed = ParsedDoc(
                    parser=(document.metadata_ or {}).get("parser", "stored"),
                    kind=document.doc_type,
                    title=document.title,
                    pages=[
                        ParsedPage(
                            page_no=page.page_no,
                            text=page.text,
                            headings=page.headings or [],
                        )
                        for page in pages
                    ],
                    ocr_candidate_pages=(document.metadata_ or {}).get("ocr_candidate_pages", []),
                )

                generated = chunk_document(
                    parsed,
                    strategy=strategy,
                    chunk_tokens=settings.chunk_tokens,
                    chunk_overlap=settings.chunk_overlap,
                )

                rows = [
                    Chunk(
                        document_id=document.id,
                        strategy=item.strategy,
                        ordinal=item.ordinal,
                        kind=item.kind,
                        page_no=item.page_no,
                        page_end=item.page_end,
                        headings=item.headings,
                        metadata_=item.metadata,
                        tokens=item.tokens,
                        sha256=item.sha256,
                        text=item.text,
                    )
                    for item in generated
                ]

                session.add_all(rows)
                await session.flush()

                total_documents += 1
                total_chunks += len(rows)

                print(f"Chunked {document.external_id}: {len(pages)} pages -> {len(rows)} chunks")

        print("\nChunking summary")
        print(f"Documents processed: {total_documents}")
        print(f"Documents skipped: {skipped_documents}")
        print(f"Chunks created: {total_chunks}")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--strategy",
        choices=["fixed", "structure"],
        default=None,
    )
    args = parser.parse_args()

    asyncio.run(main(args.strategy))
