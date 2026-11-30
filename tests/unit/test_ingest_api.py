import asyncio
import hashlib

import pytest
from fastapi import status

from cycloneready.api.routes import ingest
from cycloneready.db.models import Document, IngestItem, IngestJob

ADMIN_HEADERS = {"X-Admin-Token": "test-admin-token"}


def make_record(number: int, source: str = "NDMA") -> dict:
    content = f"test document {number}"
    return {
        "url": f"https://example.com/{number}.pdf",
        "source": source,
        "title": f"Test document {number}",
        "status": "downloaded",
        "sha256": hashlib.sha256(content.encode()).hexdigest(),
    }


@pytest.fixture
def mock_ingest(monkeypatch):
    records = []
    queued_ids = []

    class FakeRedisPool:
        async def aclose(self):
            pass

    async def fake_get_redis_pool():
        return FakeRedisPool()

    def fake_manifest(_path):
        return records

    async def fake_enqueue(_pool, item_id):
        queued_ids.append(item_id)
        return object()

    monkeypatch.setattr(ingest, "get_redis_pool", fake_get_redis_pool)
    monkeypatch.setattr(ingest, "load_latest_manifest", fake_manifest)
    monkeypatch.setattr(ingest, "enqueue_ingest_item", fake_enqueue)

    return records, queued_ids


def add_item(client, record, item_status="dead"):
    async def create():
        async with client.app.state.sessionmaker() as session:
            job = IngestJob(id="testjob" + record["sha256"][:8], requested=1)
            session.add(job)
            await session.flush()

            item = IngestItem(
                job_id=job.id,
                record=record,
                status=item_status,
                attempts=3,
                error="Test failure",
            )
            session.add(item)
            await session.commit()
            return item.id

    return asyncio.run(create())


def add_parsed_document(client, record):
    async def create():
        async with client.app.state.sessionmaker() as session:
            session.add(
                Document(
                    external_id=f"f-{record['sha256'][:20]}",
                    title=record["title"],
                    doc_type="pdf",
                    sha256=record["sha256"],
                )
            )
            await session.commit()

    asyncio.run(create())


def test_ingest_requires_admin_token(client, mock_ingest):
    response = client.post("/v1/ingest")

    assert response.status_code == status.HTTP_401_UNAUTHORIZED


def test_ingest_returns_nothing_to_do(client, mock_ingest):
    response = client.post("/v1/ingest", headers=ADMIN_HEADERS)

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["status"] == "nothing_to_do"


def test_ingest_queues_new_manifest_records(client, mock_ingest):
    records, queued_ids = mock_ingest
    records.append(make_record(1))

    response = client.post("/v1/ingest", headers=ADMIN_HEADERS)

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.json()["requested"] == 1
    assert response.json()["queued"] == 1
    assert len(queued_ids) == 1


def test_ingest_respects_limit(client, mock_ingest):
    records, _ = mock_ingest
    records.extend(make_record(i) for i in range(3))

    response = client.post(
        "/v1/ingest?limit=2",
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.json()["requested"] == 2


def test_ingest_rejects_limit_above_2000(client, mock_ingest):
    response = client.post(
        "/v1/ingest?limit=2001",
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


def test_ingest_filters_by_source(client, mock_ingest):
    records, _ = mock_ingest
    records.extend(
        [
            make_record(1, "NDMA"),
            make_record(2, "IMD"),
        ]
    )

    response = client.post(
        "/v1/ingest?source=IMD",
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.json()["requested"] == 1


def test_ingest_skips_already_parsed_document(client, mock_ingest):
    records, queued_ids = mock_ingest
    record = make_record(1)
    records.append(record)
    add_parsed_document(client, record)

    response = client.post("/v1/ingest", headers=ADMIN_HEADERS)

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["status"] == "nothing_to_do"
    assert queued_ids == []


def test_retry_failed_queues_dead_items(client, mock_ingest):
    record = make_record(1)
    add_item(client, record)

    response = client.post(
        "/v1/ingest?retry_failed=true",
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.json()["requested"] == 1
    assert len(mock_ingest[1]) == 1


def test_retry_failed_filters_by_source(client, mock_ingest):
    add_item(client, make_record(1, "NDMA"))
    add_item(client, make_record(2, "IMD"))

    response = client.post(
        "/v1/ingest?retry_failed=true&source=IMD",
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.json()["requested"] == 1
