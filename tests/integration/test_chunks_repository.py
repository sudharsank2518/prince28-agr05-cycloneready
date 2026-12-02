"""Integration tests for persisted chunk repository operations."""

import pytest
from sqlalchemy import select

from cycloneready.config import Settings
from cycloneready.db.chunks import ChunkRepository
from cycloneready.db.models import Chunk, Document, Page
from cycloneready.db.session import make_engine, make_sessionmaker
from cycloneready.ingest.chunk import ChunkData


@pytest.fixture
async def db_session(database_url):
    """Provide a clean PostgreSQL session for each test."""
    settings = Settings(app_env="ci", database_url=database_url, _env_file=None)
    engine = make_engine(settings)

    try:
        async with make_sessionmaker(engine)() as session, session.begin():
            await session.execute(Chunk.__table__.delete())
            await session.execute(Page.__table__.delete())
            await session.execute(Document.__table__.delete())
            yield session
    finally:
        await engine.dispose()


def make_chunk(
    strategy: str,
    ordinal: int,
    *,
    page_no: int = 1,
    metadata: dict | None = None,
) -> ChunkData:
    """Build a small valid chunk for repository tests."""
    value = f"{strategy} chunk {ordinal}"
    return ChunkData(
        strategy=strategy,
        ordinal=ordinal,
        kind="text",
        page_no=page_no,
        page_end=page_no,
        headings=["Preparedness"],
        metadata=metadata or {"document_kind": "pdf"},
        tokens=4,
        sha256=f"{ordinal:064x}",
        text=value,
    )


async def add_document(
    session,
    external_id: str,
    *,
    doc_type: str = "pdf",
    with_page: bool = True,
    metadata: dict | None = None,
) -> Document:
    document = Document(
        external_id=external_id,
        title=f"Test document {external_id}",
        sha256=f"{int(external_id):064x}",
        doc_type=doc_type,
        metadata_=metadata or {},
    )
    session.add(document)
    await session.flush()

    if with_page:
        session.add(
            Page(
                document_id=document.id,
                page_no=1,
                text="Cyclone preparedness information.",
                headings=["Preparedness"],
            )
        )
        await session.flush()

    return document


async def test_pages_exists_and_todo(db_session):
    repository = ChunkRepository(db_session)

    parsed = await add_document(db_session, "1")
    unchunked = await add_document(db_session, "2")
    record = await add_document(db_session, "3", doc_type="record")
    no_pages = await add_document(db_session, "4", with_page=False)

    await repository.replace(
        parsed.id,
        "fixed",
        [make_chunk("fixed", 0)],
    )

    pages = await repository.pages(parsed.id)

    assert len(pages) == 1
    assert pages[0].page_no == 1
    assert await repository.exists(parsed.id, "fixed") is True
    assert await repository.exists(parsed.id, "structure") is False

    fixed_todo = await repository.todo("fixed")
    structure_todo = await repository.todo("structure")

    assert [document.id for document in fixed_todo] == [unchunked.id]
    assert [document.id for document in structure_todo] == [
        parsed.id,
        unchunked.id,
    ]
    assert record.id not in [document.id for document in structure_todo]
    assert no_pages.id not in [document.id for document in structure_todo]


async def test_replace_is_idempotent_and_preserves_other_strategy(db_session):
    repository = ChunkRepository(db_session)
    document = await add_document(db_session, "10")

    await repository.replace(
        document.id,
        "fixed",
        [make_chunk("fixed", 0), make_chunk("fixed", 1, page_no=2)],
    )
    await repository.replace(
        document.id,
        "structure",
        [make_chunk("structure", 0)],
    )

    replaced = await repository.replace(
        document.id,
        "fixed",
        [make_chunk("fixed", 0, metadata={"document_kind": "pdf", "version": 2})],
    )

    rows = list(
        (
            await db_session.scalars(
                select(Chunk)
                .where(Chunk.document_id == document.id)
                .order_by(Chunk.strategy, Chunk.ordinal)
            )
        ).all()
    )

    assert len(replaced) == 1
    assert len(rows) == 2
    assert [(row.strategy, row.ordinal) for row in rows] == [
        ("fixed", 0),
        ("structure", 0),
    ]
    fixed = next(row for row in rows if row.strategy == "fixed")
    assert fixed.metadata_["version"] == 2

    with pytest.raises(ValueError, match="Every chunk must use the requested strategy"):
        await repository.replace(
            document.id,
            "fixed",
            [make_chunk("structure", 1)],
        )


async def test_refresh_metadata_preserves_chunk_metadata(db_session):
    repository = ChunkRepository(db_session)
    document = await add_document(
        db_session,
        "20",
        metadata={"doc_kind": "guideline", "year": 2025},
    )

    await repository.replace(
        document.id,
        "structure",
        [
            make_chunk(
                "structure",
                0,
                metadata={"document_kind": "pdf", "section": "Cyclone safety"},
            )
        ],
    )

    refreshed = await repository.refresh_metadata(document.id)
    chunk = await db_session.scalar(select(Chunk).where(Chunk.document_id == document.id))

    assert refreshed == 1
    assert chunk.metadata_["document_kind"] == "pdf"
    assert chunk.metadata_["section"] == "Cyclone safety"
    assert chunk.metadata_["document_metadata"] == {
        "doc_kind": "guideline",
        "year": 2025,
    }


async def test_refresh_metadata_rejects_missing_document(db_session):
    repository = ChunkRepository(db_session)

    with pytest.raises(ValueError, match="Document 999999 does not exist"):
        await repository.refresh_metadata(999999)


async def test_sample_is_repeatable_and_can_filter_non_pdfs(db_session):
    repository = ChunkRepository(db_session)
    pdf = await add_document(db_session, "30")
    csv = await add_document(db_session, "31", doc_type="csv")

    await repository.replace(
        pdf.id,
        "fixed",
        [make_chunk("fixed", ordinal) for ordinal in range(5)],
    )
    await repository.replace(
        csv.id,
        "fixed",
        [
            make_chunk(
                "fixed",
                10,
                metadata={"document_kind": "csv"},
            )
        ],
    )

    first = await repository.sample("fixed", limit=3, seed=11)
    second = await repository.sample("fixed", limit=3, seed=11)
    all_pdfs = await repository.sample("fixed", limit=20, seed=11)
    all_documents = await repository.sample(
        "fixed",
        limit=20,
        seed=11,
        pdf_only=False,
    )
    empty = await repository.sample("fixed", limit=0, seed=11)

    assert [chunk.id for chunk in first] == [chunk.id for chunk in second]
    assert len(first) == 3
    assert all(chunk.document_id == pdf.id for chunk in all_pdfs)
    assert len(all_pdfs) == 5
    assert len(all_documents) == 6
    assert any(chunk.document_id == csv.id for chunk in all_documents)
    assert empty == []


async def test_sample_rejects_negative_limit(db_session):
    repository = ChunkRepository(db_session)

    with pytest.raises(ValueError, match="limit cannot be negative"):
        await repository.sample("fixed", limit=-1)
