"""Tests for ingestion worker embedding and retry behavior."""

import asyncio
from types import SimpleNamespace

import pytest
from arq import Retry
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from cycloneready.config import Settings
from cycloneready.db.models import Base, IngestItem, IngestJob
from cycloneready.ingest.embed import EmbeddingError
from cycloneready.workers import ingest as worker


@pytest.fixture
def worker_db(tmp_path):
    """Create an isolated SQLite database for worker tests."""

    database_path = tmp_path / "worker.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)

    async def create_schema():
        async with engine.begin() as connection:
            await connection.run_sync(
                lambda sync_connection: Base.metadata.create_all(
                    sync_connection,
                    tables=[
                        table
                        for table in Base.metadata.sorted_tables
                        if table.name != "embedding_cache"
                    ],
                )
            )

    asyncio.run(create_schema())

    yield sessionmaker

    asyncio.run(engine.dispose())


def prepare_worker(monkeypatch, tmp_path, embed_result=None, embed_error=None):
    """Mock download, parsing, storage, and embedding dependencies."""

    downloaded_file = tmp_path / "sample.csv"
    downloaded_file.write_text("sample", encoding="utf-8")

    class FakeFetcher:
        def __init__(self, **kwargs):
            self.latest = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def fetch_one(self, record):
            self.latest[record["url"]] = {
                "file_path": str(downloaded_file),
                "sha256": "a" * 64,
            }
            return {"result": "downloaded"}

    parsed = SimpleNamespace(
        parser="ibtracs_csv",
        pages=[SimpleNamespace(text="sample page")],
    )

    async def fake_save_document(**kwargs):
        return SimpleNamespace(id=123, metadata_={})

    embed_calls = []

    async def fake_embed_chunks(*args, **kwargs):
        embed_calls.append({"args": args, "kwargs": kwargs})
        if embed_error is not None:
            raise embed_error
        return embed_result or {"embedded": 1}

    monkeypatch.setattr(worker, "Fetcher", FakeFetcher)
    monkeypatch.setattr(worker, "parse_file", lambda path: parsed)
    monkeypatch.setattr(worker, "save_document", fake_save_document)
    monkeypatch.setattr(worker, "embed_chunks", fake_embed_chunks)

    settings = Settings(
        app_env="ci",
        database_url="sqlite+aiosqlite:///unused.db",
        manifest_file=tmp_path / "manifest.jsonl",
    )

    ctx = {
        "settings": settings,
        "sessionmaker": None,
        "embedder": object(),
        "embed_pace": None,
    }

    return ctx, embed_calls


async def create_item(sessionmaker):
    """Insert one queued ingestion item and return its ID."""

    async with sessionmaker() as session:
        job = IngestJob(
            id="worker-test-job",
            requested=1,
            items=[
                IngestItem(
                    record={
                        "id": "sample-001",
                        "url": "https://example.com/sample.csv",
                    },
                    status="queued",
                    attempts=0,
                )
            ],
        )
        session.add(job)
        await session.commit()
        return job.items[0].id


async def read_item(sessionmaker, item_id):
    """Read the persisted ingestion item."""

    async with sessionmaker() as session:
        return await session.get(IngestItem, item_id)


def test_worker_embeds_before_marking_item_completed(worker_db, monkeypatch, tmp_path):
    """A successful item is completed only after embedding succeeds."""

    async def run():
        item_id = await create_item(worker_db)
        ctx, embed_calls = prepare_worker(monkeypatch, tmp_path)
        ctx["sessionmaker"] = worker_db

        await worker.ingest_document(ctx, item_id)

        item = await read_item(worker_db, item_id)

        assert item.status == "completed"
        assert item.attempts == 1
        assert item.pages == 1
        assert item.error == ""
        assert len(embed_calls) == 1
        assert embed_calls[0]["args"][2] == "structure"
        assert embed_calls[0]["kwargs"]["document_id"] == 123

    asyncio.run(run())


def test_worker_requeues_daily_quota_without_consuming_attempt(worker_db, monkeypatch, tmp_path):
    """Daily provider quota exhaustion requeues without using an attempt."""

    async def run():
        item_id = await create_item(worker_db)
        quota_error = EmbeddingError(
            "Daily quota exceeded",
            status=429,
            quota_exhausted=True,
        )
        ctx, _ = prepare_worker(
            monkeypatch,
            tmp_path,
            embed_error=quota_error,
        )
        ctx["sessionmaker"] = worker_db

        await worker.ingest_document(ctx, item_id)

        item = await read_item(worker_db, item_id)

        assert item.status == "queued"
        assert item.attempts == 0
        assert "Daily quota exceeded" in item.error

    asyncio.run(run())


def test_worker_retries_ordinary_embedding_failure(worker_db, monkeypatch, tmp_path):
    """An ordinary embedding failure follows the configured retry policy."""

    async def run():
        item_id = await create_item(worker_db)
        ctx, _ = prepare_worker(
            monkeypatch,
            tmp_path,
            embed_error=EmbeddingError("Temporary embedding failure"),
        )
        ctx["sessionmaker"] = worker_db

        with pytest.raises(Retry):
            await worker.ingest_document(ctx, item_id)

        item = await read_item(worker_db, item_id)

        assert item.status == "queued"
        assert item.attempts == 1
        assert "Temporary embedding failure" in item.error

    asyncio.run(run())
