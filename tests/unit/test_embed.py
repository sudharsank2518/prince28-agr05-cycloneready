"""Unit tests for embedding providers and vector utilities."""

import httpx
import pytest

from cycloneready.config import Settings
from cycloneready.ingest.embed import (
    MAX_INPUT_CHARS,
    ApiEmbedder,
    EmbeddingError,
    FakeEmbedder,
    TokenPace,
    build_embedder,
    cosine,
    fit,
    retry_delay,
)


def api_response(texts: list[str], dims: int = 3) -> dict:
    """Build a simple OpenAI-compatible embedding response."""
    return {
        "data": [
            {"index": index, "embedding": [1.0] + [0.0] * (dims - 1)}
            for index, _ in enumerate(texts)
        ]
    }


def test_fit_normalizes_vector():
    result = fit([3.0, 4.0], 2)

    assert result == pytest.approx([0.6, 0.8])


def test_fit_truncates_extra_dimensions():
    result = fit([3.0, 4.0, 100.0], 2)

    assert result == pytest.approx([0.6, 0.8])


def test_fit_rejects_too_short_vector():
    with pytest.raises(EmbeddingError, match="EMBED_DIMS wants 3"):
        fit([1.0, 2.0], 3)


def test_fit_rejects_zero_vector():
    with pytest.raises(EmbeddingError, match="zero-length"):
        fit([0.0, 0.0], 2)


def test_cosine_similarity():
    assert cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


def test_cosine_rejects_different_dimensions():
    with pytest.raises(ValueError, match="same dimensions"):
        cosine([1.0, 0.0], [1.0])


def test_retry_delay_numeric_and_fallback():
    assert retry_delay("5", 0) == 5.0
    assert retry_delay("0", 1) == 0.0
    assert retry_delay(None, 0) == 1.0
    assert retry_delay(None, 1) == 2.0
    assert retry_delay(None, 5) == 30.0


def test_retry_delay_caps_large_server_value():
    assert retry_delay("90", 0) == 30.0


def test_fake_embedder_is_deterministic():
    embedder = FakeEmbedder(dims=16)

    first = embedder.one("cyclone safety")
    second = embedder.one("cyclone safety")

    assert first == second
    assert len(first) == 16
    assert sum(value * value for value in first) == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_fake_embedder_tracks_calls_and_texts():
    embedder = FakeEmbedder(dims=16)

    vectors = await embedder.embed(["cyclone safety", "flood warning"])

    assert len(vectors) == 2
    assert embedder.calls == 1
    assert embedder.texts == ["cyclone safety", "flood warning"]


def test_fake_embedder_empty_text_returns_valid_vector():
    embedder = FakeEmbedder(dims=8)

    vector = embedder.one("")

    assert vector[0] == 1.0
    assert sum(value * value for value in vector) == pytest.approx(1.0)


def test_api_embedder_uses_model_templates():
    embedder = ApiEmbedder(
        "https://example.test/v1",
        "test-key",
        "gemini-embedding-2",
        3,
    )

    assert embedder._prepare("hello", query=False) == ("title: none | text: hello")
    assert embedder._prepare("hello", query=True) == ("task: search result | query: hello")

    import asyncio

    asyncio.run(embedder.aclose())


def test_api_embedder_clips_long_input():
    embedder = ApiEmbedder(
        "https://example.test/v1",
        "test-key",
        "other-model",
        3,
    )

    prepared = embedder._prepare("x" * (MAX_INPUT_CHARS + 100), query=False)

    assert len(prepared) == MAX_INPUT_CHARS

    import asyncio

    asyncio.run(embedder.aclose())


@pytest.mark.asyncio
async def test_api_embedder_batches_and_orders_results():
    received = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read()
        import json

        data = json.loads(payload)
        received.append(data)
        texts = data["input"]

        # Deliberately return results in reverse order.
        response = {
            "data": [
                {"index": index, "embedding": [float(index + 1), 0.0, 0.0]}
                for index in reversed(range(len(texts)))
            ]
        }
        return httpx.Response(200, json=response)

    client = httpx.AsyncClient(
        base_url="https://example.test/v1",
        transport=httpx.MockTransport(handler),
    )
    embedder = ApiEmbedder(
        "https://example.test/v1",
        "test-key",
        "test-model",
        3,
        batch=2,
        client=client,
    )

    try:
        vectors = await embedder.embed(["first", "second", "third"])

        assert len(received) == 2
        assert [len(item["input"]) for item in received] == [2, 1]
        assert len(vectors) == 3
        assert vectors[0][0] == pytest.approx(1.0)
        assert vectors[1][0] == pytest.approx(1.0)
        assert embedder.requests == 2
    finally:
        await embedder.aclose()


@pytest.mark.asyncio
async def test_api_embedder_retries_rate_limit():
    attempts = 0
    delays = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1

        if attempts == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "0"},
                json={"error": "rate limited"},
            )

        return httpx.Response(
            200,
            json=api_response(["hello"]),
        )

    client = httpx.AsyncClient(
        base_url="https://example.test/v1",
        transport=httpx.MockTransport(handler),
    )
    embedder = ApiEmbedder(
        "https://example.test/v1",
        "test-key",
        "test-model",
        3,
        client=client,
        sleep=fake_sleep,
    )

    try:
        vectors = await embedder.embed(["hello"])

        assert len(vectors) == 1
        assert attempts == 2
        assert delays == [0.0]
        assert embedder.requests == 2
    finally:
        await embedder.aclose()


@pytest.mark.asyncio
async def test_api_embedder_does_not_retry_unauthorized():
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(401, json={"error": "unauthorized"})

    client = httpx.AsyncClient(
        base_url="https://example.test/v1",
        transport=httpx.MockTransport(handler),
    )
    embedder = ApiEmbedder(
        "https://example.test/v1",
        "test-key",
        "test-model",
        3,
        client=client,
    )

    try:
        with pytest.raises(EmbeddingError) as error:
            await embedder.embed(["hello"])

        assert error.value.status == 401
        assert attempts == 1
    finally:
        await embedder.aclose()


@pytest.mark.asyncio
async def test_api_embedder_falls_back_to_single_requests_on_400():
    request_sizes = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        payload = json.loads(request.read())
        texts = payload["input"]
        request_sizes.append(len(texts))

        if len(texts) > 1:
            return httpx.Response(400, json={"error": "batch unsupported"})

        return httpx.Response(200, json=api_response(texts))

    client = httpx.AsyncClient(
        base_url="https://example.test/v1",
        transport=httpx.MockTransport(handler),
    )
    embedder = ApiEmbedder(
        "https://example.test/v1",
        "test-key",
        "test-model",
        3,
        batch=2,
        client=client,
    )

    try:
        vectors = await embedder.embed(["one", "two"])

        assert len(vectors) == 2
        assert request_sizes == [2, 1, 1]
        assert embedder.batch == 1
    finally:
        await embedder.aclose()


@pytest.mark.asyncio
async def test_api_embedder_falls_back_on_wrong_vector_count():
    request_sizes = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        payload = json.loads(request.read())
        texts = payload["input"]
        request_sizes.append(len(texts))

        if len(texts) > 1:
            return httpx.Response(
                200,
                json=api_response(texts[:1]),
            )

        return httpx.Response(200, json=api_response(texts))

    client = httpx.AsyncClient(
        base_url="https://example.test/v1",
        transport=httpx.MockTransport(handler),
    )
    embedder = ApiEmbedder(
        "https://example.test/v1",
        "test-key",
        "test-model",
        3,
        batch=2,
        client=client,
    )

    try:
        vectors = await embedder.embed(["one", "two"])

        assert len(vectors) == 2
        assert request_sizes == [2, 1, 1]
        assert embedder.batch == 1
    finally:
        await embedder.aclose()


@pytest.mark.asyncio
async def test_token_pace_waits_for_next_allowance():
    delays = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    pace = TokenPace(
        per_minute=6000,
        clock=lambda: 0.0,
        sleep=fake_sleep,
    )

    await pace.wait(500)
    await pace.wait(500)

    assert delays == [pytest.approx(5.0)]


def test_token_pace_rejects_nonpositive_rate():
    with pytest.raises(ValueError, match="greater than zero"):
        TokenPace(0)


def test_build_embedder_returns_none_without_api_key():
    settings = Settings(
        app_env="ci",
        embed_api_key="",
        gemini_api_key="",
    )

    assert build_embedder(settings) is None


def test_build_embedder_uses_gemini_key_fallback():
    settings = Settings(
        app_env="ci",
        gemini_api_key="test-key",  # pragma: allowlist secret -- dummy test value
        embed_model="test-model",
        embed_dims=3,
        embed_batch=4,
    )

    embedder = build_embedder(settings)

    assert isinstance(embedder, ApiEmbedder)
    assert embedder.model == "test-model"
    assert embedder.dims == 3
    assert embedder.batch == 4

    import asyncio

    asyncio.run(embedder.aclose())


def test_build_embedder_accepts_model_and_dimension_overrides():
    settings = Settings(
        app_env="ci",
        embed_api_key="test-key",  # pragma: allowlist secret -- dummy test value
        embed_model="original-model",
        embed_dims=768,
    )

    embedder = build_embedder(settings, model="override-model", dims=3)

    assert isinstance(embedder, ApiEmbedder)
    assert embedder.model == "override-model"
    assert embedder.dims == 3

    import asyncio

    asyncio.run(embedder.aclose())
