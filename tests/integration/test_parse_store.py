"""Integration tests for storing parsed documents and parsing failures."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from cycloneready.config import Settings
from cycloneready.db.models import (
    Chunk,
    CycloneObservation,
    Document,
    Page,
    ParseFailure,
)
from cycloneready.db.session import make_engine, make_sessionmaker
from cycloneready.ingest.parse import (
    CycloneObservationData,
    ParsedDoc,
    ParsedPage,
)
from cycloneready.ingest.store import save_document, save_failure


@pytest.fixture
async def db_session(database_url):
    """Provide a clean PostgreSQL session for each test."""
    settings = Settings(app_env="ci", database_url=database_url, _env_file=None)
    engine = make_engine(settings)

    try:
        async with make_sessionmaker(engine)() as session, session.begin():
            await session.execute(select(ParseFailure))
            await session.execute(Chunk.__table__.delete())
            await session.execute(Page.__table__.delete())
            await session.execute(Document.__table__.delete())
            await session.execute(ParseFailure.__table__.delete())
            yield session
    finally:
        await engine.dispose()


async def test_save_document_stores_pages_and_headings(db_session):
    parsed = ParsedDoc(
        parser="pymupdf",
        kind="pdf",
        title="Cyclone Safety Guide",
        pages=[
            ParsedPage(
                page_no=1,
                text="Cyclone preparedness information.",
                headings=["Cyclone Safety", "Preparation"],
                tables=1,
            ),
            ParsedPage(
                page_no=2,
                text="Flood safety information.",
                headings=["Cyclone Safety", "Flood Safety"],
            ),
        ],
        ocr_candidate_pages=[2],
    )

    document = await save_document(
        db_session,
        path="data/raw/test/guide.pdf",
        sha256="a" * 64,
        source_url="https://example.com/guide.pdf",
        licence="CC BY 4.0",
        parsed=parsed,
    )

    pages = list(
        (
            await db_session.scalars(
                select(Page).where(Page.document_id == document.id).order_by(Page.page_no)
            )
        ).all()
    )

    assert document.title == "Cyclone Safety Guide"
    assert document.doc_type == "pdf"
    assert document.metadata_["parser"] == "pymupdf"
    assert document.metadata_["pages"] == 2
    assert document.metadata_["tables"] == 1
    assert document.metadata_["ocr_candidate_pages"] == [2]
    assert len(pages) == 2
    assert pages[0].page_no == 1
    assert pages[0].headings == ["Cyclone Safety", "Preparation"]
    assert pages[1].headings == ["Cyclone Safety", "Flood Safety"]


async def test_save_failure_increments_attempts(db_session):
    path = "data/raw/test/broken.pdf"

    await save_failure(
        db_session,
        path=path,
        sha256="b" * 64,
        source_url="https://example.com/broken.pdf",
        reason="corrupt",
        detail="Invalid PDF structure",
    )

    await save_failure(
        db_session,
        path=path,
        sha256="b" * 64,
        source_url="https://example.com/broken.pdf",
        reason="no_text_layer",
        detail="No readable text found",
    )

    failure = await db_session.scalar(select(ParseFailure).where(ParseFailure.path == path))

    assert failure is not None
    assert failure.attempts == 2
    assert failure.reason == "no_text_layer"
    assert failure.detail == "No readable text found"


async def test_successful_parse_clears_previous_failure(db_session):
    path = "data/raw/test/recovered.pdf"

    await save_failure(
        db_session,
        path=path,
        sha256="c" * 64,
        source_url="https://example.com/recovered.pdf",
        reason="corrupt",
        detail="Initial parsing failed",
    )

    parsed = ParsedDoc(
        parser="pymupdf",
        kind="pdf",
        title="Recovered Guide",
        pages=[
            ParsedPage(
                page_no=1,
                text="Recovered cyclone safety information.",
                headings=["Safety"],
            )
        ],
    )

    document = await save_document(
        db_session,
        path=path,
        sha256="c" * 64,
        source_url="https://example.com/recovered.pdf",
        licence="CC BY 4.0",
        parsed=parsed,
    )

    failure = await db_session.scalar(select(ParseFailure).where(ParseFailure.path == path))

    assert document.title == "Recovered Guide"
    assert document.metadata_["ocr_candidate_pages"] == []
    assert failure is None


async def test_reingestion_preserves_extracted_metadata(db_session):
    parsed = ParsedDoc(
        parser="pymupdf",
        kind="pdf",
        title="Cyclone Safety Guide",
        pages=[
            ParsedPage(
                page_no=1,
                text="Cyclone preparedness information.",
                headings=["Cyclone Safety"],
            )
        ],
        ocr_candidate_pages=[1],
    )

    document = await save_document(
        db_session,
        path="data/raw/test/metadata-guide.pdf",
        sha256="d" * 64,
        source_url="https://example.com/metadata-guide.pdf",
        licence="CC BY 4.0",
        parsed=parsed,
    )

    document.metadata_ = {
        **document.metadata_,
        "doc_kind": "guideline",
        "year": 2024,
        "topics": ["cyclone preparedness"],
    }
    await db_session.flush()

    updated = await save_document(
        db_session,
        path="data/raw/test/metadata-guide.pdf",
        sha256="d" * 64,
        source_url="https://example.com/metadata-guide.pdf",
        licence="CC BY 4.0",
        parsed=parsed,
    )

    assert updated.metadata_["doc_kind"] == "guideline"
    assert updated.metadata_["year"] == 2024
    assert updated.metadata_["topics"] == ["cyclone preparedness"]
    assert updated.metadata_["parser"] == "pymupdf"
    assert updated.metadata_["ocr_candidate_pages"] == [1]


async def test_reingestion_replaces_observations_without_duplicates(db_session):
    path = "data/raw/test/observation-guide.csv"

    parsed = ParsedDoc(
        parser="pandas",
        kind="csv",
        title="Cyclone Observations",
        pages=[
            ParsedPage(
                page_no=1,
                text="Cyclone observation data.",
            )
        ],
        observations=[
            CycloneObservationData(
                storm_id="TEST20261201",
                storm_number=1,
                basin="North Indian Ocean",
                subbasin="Bay of Bengal",
                observed_at=datetime(2026, 12, 1, 6, 0, tzinfo=UTC),
                nature="Cyclonic Storm",
                latitude=13.1,
                longitude=80.3,
                wind_speed_kt=45.0,
                pressure_mb=990.0,
            )
        ],
    )

    first = await save_document(
        db_session,
        path=path,
        sha256="e" * 64,
        source_url="https://example.com/observations.csv",
        licence="CC BY 4.0",
        parsed=parsed,
    )

    await db_session.flush()

    await save_document(
        db_session,
        path=path,
        sha256="e" * 64,
        source_url="https://example.com/observations.csv",
        licence="CC BY 4.0",
        parsed=parsed,
    )

    observations = list(
        (
            await db_session.scalars(
                select(CycloneObservation).where(CycloneObservation.document_id == first.id)
            )
        ).all()
    )

    assert len(observations) == 1
    assert observations[0].storm_id == "TEST20261201"


async def test_save_document_stores_and_replaces_chunks(db_session):
    first = ParsedDoc(
        parser="test",
        kind="pdf",
        title="Chunk Test",
        pages=[
            ParsedPage(
                page_no=1,
                text="Cyclone warning. Prepare an emergency kit. Follow official alerts.",
                headings=["Preparedness"],
            )
        ],
    )

    document = await save_document(
        db_session,
        path="data/raw/test/chunks.pdf",
        sha256="b" * 64,
        source_url=None,
        licence=None,
        parsed=first,
    )

    chunks = list(
        (
            await db_session.scalars(
                select(Chunk).where(Chunk.document_id == document.id).order_by(Chunk.ordinal)
            )
        ).all()
    )

    assert chunks
    assert all(chunk.strategy == "structure" for chunk in chunks)
    assert all(chunk.text.strip() for chunk in chunks)

    second = ParsedDoc(
        parser="test",
        kind="pdf",
        title="Chunk Test Updated",
        pages=[
            ParsedPage(
                page_no=1,
                text="Updated flood safety instructions. Move to higher ground.",
                headings=["Flood Safety"],
            )
        ],
    )

    await save_document(
        db_session,
        path="data/raw/test/chunks.pdf",
        sha256="b" * 64,
        source_url=None,
        licence=None,
        parsed=second,
    )

    updated_chunks = list(
        (
            await db_session.scalars(
                select(Chunk).where(Chunk.document_id == document.id).order_by(Chunk.ordinal)
            )
        ).all()
    )

    assert updated_chunks
    assert all("Updated flood safety" in chunk.text for chunk in updated_chunks)
    assert len(updated_chunks) == 1
