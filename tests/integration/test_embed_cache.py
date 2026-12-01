"""Integration tests for the PostgreSQL embedding cache."""

import uuid

import pytest

from cycloneready.db.models import Chunk, Document
from cycloneready.db.session import make_engine, make_sessionmaker
from cycloneready.ingest.embed import (
    FakeEmbedder,
    cache_counts,
    embed_chunks,
    missing,
)


@pytest.fixture
async def embedding_data(database_url):
    """Create a document with two text chunks and one parent chunk."""
    engine = make_engine(
        __import__("cycloneready.config", fromlist=["Settings"]).Settings(
            app_env="ci",
            database_url=database_url,
            _env_file=None,
        )
    )

    async with make_sessionmaker(engine)() as session:
        document = Document(
            external_id=f"EMBED-{uuid.uuid4().hex[:12]}",
            title="Embedding cache integration test",
            sha256=uuid.uuid4().hex * 2,
            metadata_={},
        )
        session.add(document)
        await session.flush()

        session.add_all(
            [
                Chunk(
                    document_id=document.id,
                    strategy="structure",
                    ordinal=0,
                    kind="text",
                    page_no=1,
                    page_end=1,
                    tokens=5,
                    sha256="a" * 64,
                    text="Cyclone preparedness and evacuation guidance.",
                ),
                Chunk(
                    document_id=document.id,
                    strategy="structure",
                    ordinal=1,
                    kind="text",
                    page_no=2,
                    page_end=2,
                    tokens=5,
                    sha256="b" * 64,
                    text="Flood safety and emergency shelter guidance.",
                ),
                Chunk(
                    document_id=document.id,
                    strategy="structure",
                    ordinal=2,
                    kind="parent",
                    page_no=1,
                    page_end=2,
                    tokens=10,
                    sha256="c" * 64,
                    text="Parent summary containing both topics.",
                ),
            ]
        )
        await session.commit()

        yield engine, document.id

    await engine.dispose()


@pytest.mark.asyncio
async def test_embedding_cache_is_idempotent(embedding_data):
    engine, document_id = embedding_data
    embedder = FakeEmbedder(model="cache-test-model", dims=16)
    progress = []

    async with make_sessionmaker(engine)() as session:
        # Initially, only the two text chunks should be missing.
        todo = await missing(
            session,
            embedder,
            "structure",
            document_id,
        )

        assert len(todo) == 2

        # First run should embed and cache both chunks.
        first = await embed_chunks(
            session,
            embedder,
            "structure",
            batch=2,
            document_id=document_id,
            progress=lambda embedded, tokens, batches: progress.append((embedded, tokens, batches)),
        )

        assert first["embedded"] == 2
        assert first["tokens"] > 0
        assert first["batches"] == 1
        assert embedder.calls == 1
        assert len(progress) == 1
        assert progress[0][0] == 2

        # Both vectors should now be available in the cache.
        total, cached, absent = await cache_counts(
            session,
            embedder,
            "structure",
        )

        assert (total, cached, absent) == (2, 2, 0)

        # No missing chunks should remain.
        assert (
            await missing(
                session,
                embedder,
                "structure",
                document_id,
            )
            == []
        )

        # Second run should reuse the cache and call no provider.
        second = await embed_chunks(
            session,
            embedder,
            "structure",
            document_id=document_id,
        )

        assert second == {
            "embedded": 0,
            "tokens": 0,
            "batches": 0,
        }
        assert embedder.calls == 1


@pytest.mark.asyncio
async def test_cache_is_specific_to_model_and_dimensions(embedding_data):
    engine, document_id = embedding_data
    first_embedder = FakeEmbedder(model="model-one", dims=16)
    second_embedder = FakeEmbedder(model="model-two", dims=16)
    different_size = FakeEmbedder(model="model-one", dims=8)

    async with make_sessionmaker(engine)() as session:
        await embed_chunks(
            session,
            first_embedder,
            "structure",
            document_id=document_id,
        )

        # A different model must not reuse the first model's vectors.
        assert (
            len(
                await missing(
                    session,
                    second_embedder,
                    "structure",
                    document_id,
                )
            )
            == 2
        )

        # The same model with different dimensions must also be missing.
        assert (
            len(
                await missing(
                    session,
                    different_size,
                    "structure",
                    document_id,
                )
            )
            == 2
        )

        # The original model and dimensions should still be cached.
        assert (
            await missing(
                session,
                first_embedder,
                "structure",
                document_id,
            )
            == []
        )


@pytest.mark.asyncio
async def test_parent_chunks_are_not_embedded(embedding_data):
    engine, document_id = embedding_data
    embedder = FakeEmbedder(model="parent-test", dims=8)

    async with make_sessionmaker(engine)() as session:
        result = await embed_chunks(
            session,
            embedder,
            "structure",
            document_id=document_id,
        )

        assert result["embedded"] == 2
        assert len(embedder.texts) == 2
        assert all("Parent summary" not in text for text in embedder.texts)

        total, cached, absent = await cache_counts(
            session,
            embedder,
            "structure",
        )

        assert (total, cached, absent) == (2, 2, 0)
