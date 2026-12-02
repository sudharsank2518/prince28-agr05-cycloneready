"""Database operations for searchable document chunks."""

from __future__ import annotations

import random
from collections.abc import Sequence

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from cycloneready.db.models import Chunk, Document, Page
from cycloneready.ingest.chunk import ChunkData


class ChunkRepository:
    """Read and replace persisted chunks without managing transactions."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def pages(self, document_id: int) -> list[Page]:
        """Return a document's pages in page-number order."""
        result = await self.session.execute(
            select(Page).where(Page.document_id == document_id).order_by(Page.page_no)
        )
        return list(result.scalars().all())

    async def exists(self, document_id: int, strategy: str) -> bool:
        """Return whether a document has chunks for the requested strategy."""
        result = await self.session.execute(
            select(
                exists().where(
                    Chunk.document_id == document_id,
                    Chunk.strategy == strategy,
                )
            )
        )
        return bool(result.scalar())

    async def todo(self, strategy: str) -> list[Document]:
        """Return parsed documents with pages but no chunks for this strategy."""
        has_pages = exists().where(Page.document_id == Document.id)
        has_chunks = exists().where(
            Chunk.document_id == Document.id,
            Chunk.strategy == strategy,
        )

        result = await self.session.execute(
            select(Document)
            .where(
                Document.doc_type != "record",
                has_pages,
                ~has_chunks,
            )
            .order_by(Document.id)
        )
        return list(result.scalars().all())

    async def replace(
        self,
        document_id: int,
        strategy: str,
        chunks: Sequence[ChunkData],
    ) -> list[Chunk]:
        """Replace one document's chunks for one strategy."""
        if any(chunk.strategy != strategy for chunk in chunks):
            raise ValueError("Every chunk must use the requested strategy")

        await self.session.execute(
            delete(Chunk).where(
                Chunk.document_id == document_id,
                Chunk.strategy == strategy,
            )
        )

        rows = [
            Chunk(
                document_id=document_id,
                strategy=chunk.strategy,
                ordinal=chunk.ordinal,
                kind=chunk.kind,
                page_no=chunk.page_no,
                page_end=chunk.page_end,
                headings=chunk.headings,
                metadata_=dict(chunk.metadata),
                tokens=chunk.tokens,
                sha256=chunk.sha256,
                text=chunk.text,
            )
            for chunk in chunks
        ]

        self.session.add_all(rows)
        await self.session.flush()
        return rows

    async def refresh_metadata(self, document_id: int) -> int:
        """Refresh document-level metadata on chunks without losing chunk metadata."""
        document = await self.session.get(Document, document_id)
        if document is None:
            raise ValueError(f"Document {document_id} does not exist")

        result = await self.session.execute(select(Chunk).where(Chunk.document_id == document_id))
        chunks = result.scalars().all()

        document_metadata = dict(document.metadata_ or {})
        for chunk in chunks:
            metadata = dict(chunk.metadata_ or {})
            metadata["document_metadata"] = document_metadata
            chunk.metadata_ = metadata

        await self.session.flush()
        return len(chunks)

    async def sample(
        self,
        strategy: str,
        limit: int = 5,
        seed: int = 11,
        pdf_only: bool = True,
    ) -> list[Chunk]:
        """Return a repeatable sample of persisted chunks."""
        if limit < 0:
            raise ValueError("limit cannot be negative")

        statement = (
            select(Chunk)
            .join(Document, Chunk.document_id == Document.id)
            .where(Chunk.strategy == strategy)
            .order_by(Chunk.document_id, Chunk.ordinal)
        )

        if pdf_only:
            statement = statement.where(Chunk.metadata_["document_kind"].as_string() == "pdf")

        result = await self.session.execute(statement)
        chunks = list(result.scalars().all())

        return random.Random(seed).sample(chunks, min(limit, len(chunks)))
