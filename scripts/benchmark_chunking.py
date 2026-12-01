"""Compare fixed and structure-aware chunking across stored documents."""

import asyncio
import re
from statistics import mean

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from cycloneready.config import get_settings
from cycloneready.db.models import Document
from cycloneready.db.session import make_engine, make_sessionmaker
from cycloneready.ingest.chunk import chunk_document
from cycloneready.ingest.parse import ParsedDoc, ParsedPage


async def main():
    settings = get_settings()
    engine = make_engine(settings)
    sessionmaker = make_sessionmaker(engine)

    try:
        async with sessionmaker() as session:
            documents = list(
                (
                    await session.scalars(
                        select(Document)
                        .where(Document.doc_type != "record")
                        .options(selectinload(Document.pages))
                        .order_by(Document.id)
                    )
                ).all()
            )

        parsed_documents = []
        page_count = 0

        for document in documents:
            pages = [
                ParsedPage(
                    page_no=page.page_no,
                    text=page.text,
                    headings=page.headings or [],
                )
                for page in sorted(document.pages, key=lambda item: item.page_no)
            ]

            if not pages:
                continue

            page_count += len(pages)
            parsed_documents.append(
                ParsedDoc(
                    parser=(document.metadata_ or {}).get("parser", "unknown"),
                    kind=document.doc_type,
                    title=document.title,
                    pages=pages,
                )
            )

        print(f"Documents: {len(parsed_documents)} | Pages: {page_count}")
        print(
            f"Chunk target: {settings.chunk_tokens} tokens | "
            f"Overlap: {settings.chunk_overlap} tokens"
        )

        results = {}

        for strategy in ("fixed", "structure"):
            chunks = []

            for parsed in parsed_documents:
                chunks.extend(
                    chunk_document(
                        parsed,
                        strategy=strategy,
                        chunk_tokens=settings.chunk_tokens,
                        chunk_overlap=settings.chunk_overlap,
                    )
                )

            tokens = [chunk.tokens for chunk in chunks]
            oversized = sum(token_count > settings.chunk_tokens for token_count in tokens)

            results[strategy] = chunks

            print(f"\n{strategy.upper()}")
            print(f"  Chunks: {len(chunks)}")
            print(f"  Average tokens: {mean(tokens):.1f}" if tokens else "  Average tokens: 0")
            print(f"  Maximum tokens: {max(tokens, default=0)}")
            print(f"  Over target: {oversized}")

        print("\n10 SAMPLE CHUNKS — inspect content and boundaries")
        for strategy, chunks in results.items():
            print(f"\n--- {strategy.upper()} ---")
            if not chunks:
                print("No chunks generated.")
                continue

            sample_indexes = sorted({round(i * (len(chunks) - 1) / 4) for i in range(5)})

            for index in sample_indexes:
                chunk = chunks[index]
                preview = re.sub(r"\s+", " ", chunk.text).strip()
                if len(preview) > 220:
                    preview = preview[:220] + "..."

                print(
                    f"[{index + 1}] kind={chunk.kind} "
                    f"page={chunk.page_no} tokens={chunk.tokens} "
                    f"headings={chunk.headings}"
                )
                print(f"    {preview}")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
