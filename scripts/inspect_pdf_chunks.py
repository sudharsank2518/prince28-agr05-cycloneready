"""Compare chunking on PDFs and inspect representative chunks."""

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

    try:
        async with make_sessionmaker(engine)() as session:
            documents = list(
                (
                    await session.scalars(
                        select(Document)
                        .where(Document.doc_type == "pdf")
                        .options(selectinload(Document.pages))
                        .order_by(Document.title)
                    )
                ).all()
            )

        all_chunks = {"fixed": [], "structure": []}
        per_document = []

        for document in documents:
            pages = [
                ParsedPage(
                    page_no=p.page_no,
                    text=p.text,
                    headings=p.headings or [],
                )
                for p in sorted(document.pages, key=lambda p: p.page_no)
            ]
            parsed = ParsedDoc(
                parser=(document.metadata_ or {}).get("parser", "unknown"),
                kind=document.doc_type,
                title=document.title,
                pages=pages,
            )

            generated = {}
            for strategy in ("fixed", "structure"):
                generated[strategy] = chunk_document(
                    parsed,
                    strategy=strategy,
                    chunk_tokens=settings.chunk_tokens,
                    chunk_overlap=settings.chunk_overlap,
                )
                all_chunks[strategy].extend(generated[strategy])

            per_document.append((document.title, generated["structure"]))

        pdf_page_count = sum(len(document.pages) for document in documents)

        print(f"PDF documents: {len(documents)}")
        print(f"PDF pages: {pdf_page_count}")

        for strategy, chunks in all_chunks.items():
            tokens = [chunk.tokens for chunk in chunks]
            print(f"\n{strategy.upper()}")
            print(f"  Chunks: {len(chunks)}")
            print(f"  Average tokens: {mean(tokens):.1f}" if tokens else "  Average tokens: 0")
            print(f"  Maximum tokens: {max(tokens, default=0)}")
            print(f"  Over target: {sum(token > settings.chunk_tokens for token in tokens)}")
            print(f"  Tables: {sum(chunk.kind == 'table' for chunk in chunks)}")
            print(f"  Lists: {sum(chunk.kind == 'list' for chunk in chunks)}")
            print(f"  Code: {sum(chunk.kind == 'code' for chunk in chunks)}")
            print(f"  Chunks with headings: {sum(bool(chunk.headings) for chunk in chunks)}")

        samples = []
        for title, chunks in per_document:
            if not chunks:
                continue
            candidate = next(
                (chunk for chunk in chunks if chunk.headings),
                chunks[0],
            )
            samples.append((title, candidate))

        special = next(
            (
                (title, chunk)
                for title, chunks in per_document
                for chunk in chunks
                if chunk.kind in {"table", "list", "code"}
            ),
            None,
        )

        if special:
            samples.append(special)
        elif per_document and per_document[0][1]:
            chunks = per_document[0][1]
            samples.append((per_document[0][0], chunks[len(chunks) // 2]))

        print("\n10 PDF CHUNK SAMPLES (STRUCTURE)")

        for index, (title, chunk) in enumerate(samples[:10], 1):
            preview = re.sub(r"\s+", " ", chunk.text).strip()[:200]

            print(
                f"\n[{index}] {title} | page={chunk.page_no} "
                f"| kind={chunk.kind} | tokens={chunk.tokens}"
            )
            print(f"    headings={chunk.headings}")
            print(f"    {preview}")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
