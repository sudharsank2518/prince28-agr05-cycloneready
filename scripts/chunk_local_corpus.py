"""Generate or rebuild searchable chunks for locally copied PDF documents."""

import argparse
import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from cycloneready.config import get_settings
from cycloneready.db.chunks import ChunkRepository
from cycloneready.db.models import Document
from cycloneready.ingest.chunk import chunk_document
from cycloneready.ingest.parse import ParsedDoc, ParsedPage

LOCAL_DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5433/app"  # pragma: allowlist secret


async def main(
    strategy: str | None = None,
    rebuild: bool = False,
    tokens: int | None = None,
) -> None:
    settings = get_settings()
    strategy = strategy or settings.chunk_strategy
    chunk_tokens = tokens if tokens is not None else settings.chunk_tokens

    if strategy not in {"fixed", "structure"}:
        raise ValueError("Unsupported chunk strategy.")
    if chunk_tokens <= 0:
        raise ValueError("Chunk size must be greater than zero.")

    engine = create_async_engine(LOCAL_DATABASE_URL, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    total_documents = 0
    skipped_documents = 0
    total_chunks = 0

    try:
        async with session_factory() as session, session.begin():
            repository = ChunkRepository(session)

            result = await session.execute(
                select(Document)
                .where(Document.doc_type == "pdf")
                .options(selectinload(Document.pages))
                .order_by(Document.external_id)
            )
            documents = list(result.scalars().unique())

            todo_ids = {document.id for document in await repository.todo(strategy)}

            print(f"Local PDF documents found: {len(documents)}")
            print(f"Strategy: {strategy}")
            print(f"Chunk size: {chunk_tokens} tokens")
            print(f"Overlap: {settings.chunk_overlap} tokens")
            print(f"Rebuild: {rebuild}\n")

            for document in documents:
                if not rebuild and document.id not in todo_ids:
                    print(f"Skipping {document.external_id}: chunks already exist")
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
                    chunk_tokens=chunk_tokens,
                    chunk_overlap=settings.chunk_overlap,
                )

                rows = await repository.replace(
                    document.id,
                    strategy,
                    generated,
                )

                total_documents += 1
                total_chunks += len(rows)

                action = "Rebuilt" if rebuild else "Chunked"
                print(f"{action} {document.external_id}: {len(pages)} pages -> {len(rows)} chunks")

        print("\nChunking summary")
        print(f"Documents processed: {total_documents}")
        print(f"Documents skipped: {skipped_documents}")
        print(f"Chunks created/replaced: {total_chunks}")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--strategy", choices=["fixed", "structure"])
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--tokens", type=int)
    args = parser.parse_args()

    asyncio.run(main(args.strategy, args.rebuild, args.tokens))
