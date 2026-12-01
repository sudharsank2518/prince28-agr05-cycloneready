"""Embedding providers, vector utilities, and embedding cache operations."""

import asyncio
import hashlib
import math
import re
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Protocol

import httpx
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from cycloneready.config import Settings
from cycloneready.db.models import Chunk, EmbeddingCache

RETRYABLE = {408, 425, 429, 500, 502, 503, 504}
MAX_INPUT_CHARS = 8000

TEMPLATES = {
    "gemini-embedding-2": {
        "document": "title: none | text: {text}",
        "query": "task: search result | query: {text}",
    }
}


def is_daily_quota_error(message: str) -> bool:
    """Identify provider daily embedding quota exhaustion."""
    message = message.lower()
    quota_markers = ("quota exceeded", "quota exhausted")
    daily_markers = (
        "per day",
        "/day",
        "daily",
        "requests/day",
        "request/day",
    )
    return any(marker in message for marker in quota_markers) and any(
        marker in message for marker in daily_markers
    )


class EmbeddingError(Exception):
    """An embedding provider or vector error."""

    def __init__(
        self,
        message: str,
        status: int | None = None,
        quota_exhausted: bool = False,
    ):
        super().__init__(message)
        self.status = status
        self.quota_exhausted = quota_exhausted


class Embedder(Protocol):
    """Common interface implemented by all embedding providers."""

    model: str
    dims: int

    async def embed(
        self,
        texts: list[str],
        query: bool = False,
    ) -> list[list[float]]:
        """Convert texts into normalized vectors."""


def fit(vector: list[float], dims: int) -> list[float]:
    """Truncate a vector to the requested dimensions and L2-normalize it."""

    if len(vector) < dims:
        raise EmbeddingError(
            f"Provider returned {len(vector)} dimensions; EMBED_DIMS wants {dims}."
        )

    result = [float(value) for value in vector[:dims]]
    norm = math.sqrt(math.fsum(value * value for value in result))

    if norm == 0:
        raise EmbeddingError("Cannot normalize a zero-length vector.")

    return [value / norm for value in result]


def cosine(a: list[float], b: list[float]) -> float:
    """Calculate cosine similarity for normalized vectors."""

    if len(a) != len(b):
        raise ValueError("Vectors must have the same dimensions.")

    return math.fsum(x * y for x, y in zip(a, b, strict=True))


def retry_delay(value: str | None, attempt: int) -> float:
    """Parse Retry-After as seconds or an HTTP date."""

    if value:
        try:
            return min(30.0, max(0.0, float(value)))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(value)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                return min(
                    30.0,
                    max(0.0, (retry_at - datetime.now(UTC)).total_seconds()),
                )
            except (TypeError, ValueError, OverflowError):
                pass

    return min(30.0, 2.0**attempt)


class ApiEmbedder:
    """OpenAI-compatible embedding API with batching and retries."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        dims: int,
        *,
        batch: int = 16,
        timeout: float = 30.0,
        max_attempts: int = 4,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.model = model
        self.dims = dims
        self.batch = max(1, batch)
        self.max_attempts = max(1, max_attempts)
        self.sleep = sleep
        self.requests = 0
        self._client = client or httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )

    def _prepare(self, text: str, query: bool) -> str:
        """Apply a model-specific template and input-length limit."""

        template = TEMPLATES.get(self.model, {})
        key = "query" if query else "document"
        text = text[:MAX_INPUT_CHARS]
        return template.get(key, "{text}").format(text=text)

    async def _post(self, inputs: list[str]) -> list[list[float]]:
        """Send one API request and preserve the provider's input order."""

        for attempt in range(self.max_attempts):
            self.requests += 1

            try:
                response = await self._client.post(
                    "/embeddings",
                    json={
                        "model": self.model,
                        "input": inputs,
                        "dimensions": self.dims,
                    },
                )
            except httpx.TransportError as exc:
                if attempt + 1 >= self.max_attempts:
                    raise EmbeddingError(f"Embedding transport failed: {exc}") from exc

                await self.sleep(retry_delay(None, attempt))
                continue

            if response.status_code in RETRYABLE:
                if attempt + 1 >= self.max_attempts:
                    retry_after = response.headers.get("Retry-After", "not provided")
                    detail = response.text[:1500]
                    raise EmbeddingError(
                        f"Embedding API failed after retries: {response.status_code}; "
                        f"Retry-After: {retry_after}; Response: {detail}",
                        status=response.status_code,
                        quota_exhausted=is_daily_quota_error(detail),
                    )

                await self.sleep(retry_delay(response.headers.get("Retry-After"), attempt))
                continue

            if response.is_error:
                raise EmbeddingError(
                    f"Embedding API returned {response.status_code}: {response.text}",
                    status=response.status_code,
                )

            try:
                payload = response.json()
                data = payload["data"]

                if not isinstance(data, list):
                    raise TypeError("API response data must be a list.")

                if data and all(isinstance(item, dict) and "index" in item for item in data):
                    data = sorted(data, key=lambda item: item["index"])

                return [fit(item["embedding"], self.dims) for item in data]
            except (KeyError, TypeError, ValueError) as exc:
                raise EmbeddingError(f"Invalid embedding API response: {exc}") from exc

        raise EmbeddingError("Embedding API request failed.")

    async def embed(
        self,
        texts: list[str],
        query: bool = False,
    ) -> list[list[float]]:
        """Embed texts in batches, falling back to individual requests."""

        prepared = [self._prepare(text, query) for text in texts]
        results = []
        position = 0

        while position < len(prepared):
            group = prepared[position : position + self.batch]

            try:
                vectors = await self._post(group)

                if len(vectors) != len(group):
                    raise EmbeddingError("Provider returned the wrong number of vectors.")

                results.extend(vectors)
                position += len(group)

            except EmbeddingError as exc:
                if self.batch > 1 and (exc.status == 400 or "wrong number" in str(exc).lower()):
                    self.batch = 1
                    continue

                raise

        return results

    async def aclose(self) -> None:
        """Close the HTTP client."""

        await self._client.aclose()


class LocalEmbedder:
    """Optional local CPU embedding provider using fastembed."""

    def __init__(self, name: str, dims: int | None = None):
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:
            raise EmbeddingError(
                "Local embeddings require the optional fastembed package."
            ) from exc

        self.engine = TextEmbedding(model_name=name)
        self.model = f"local:{name}"

        if dims is None:
            sample = list(self.engine.embed(["size"]))
            if not sample:
                raise EmbeddingError("Local model returned no embedding.")
            dims = len(sample[0])

        self.dims = dims

    async def embed(
        self,
        texts: list[str],
        query: bool = False,
    ) -> list[list[float]]:
        """Run local embedding outside the asyncio event loop."""

        def run() -> list[list[float]]:
            if query and hasattr(self.engine, "query_embed"):
                vectors = self.engine.query_embed(texts)
            else:
                vectors = self.engine.embed(texts)

            return [fit(vector.tolist(), self.dims) for vector in vectors]

        return await asyncio.to_thread(run)


class FakeEmbedder:
    """Deterministic word-hash embedder for tests and CI."""

    def __init__(self, model: str = "fake-embed", dims: int = 64):
        self.model = model
        self.dims = dims
        self.calls = 0
        self.texts: list[str] = []

    def one(self, text: str) -> list[float]:
        """Create a deterministic normalized vector from word hashes."""

        vector = [0.0] * self.dims
        words = re.findall(r"[a-z0-9]+", text.lower())

        for word in words:
            digest = hashlib.blake2b(
                word.encode("utf-8"),
                digest_size=8,
            ).digest()
            slot = int.from_bytes(digest, "big") % self.dims
            vector[slot] += 1.0

        if not words:
            vector[0] = 1.0

        return fit(vector, self.dims)

    async def embed(
        self,
        texts: list[str],
        query: bool = False,
    ) -> list[list[float]]:
        """Return deterministic vectors and track calls."""

        self.calls += 1
        self.texts.extend(texts)
        return [self.one(text) for text in texts]


class TokenPace:
    """Simple token-per-minute rate limiter."""

    def __init__(
        self,
        per_minute: int,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        if per_minute <= 0:
            raise ValueError("Token rate must be greater than zero.")

        self._per_second = per_minute / 60
        self._next = 0.0
        self.clock = clock
        self.sleep = sleep

    async def wait(self, tokens: int) -> None:
        """Wait until the next token allowance is available."""

        now = self.clock()
        delay = max(0.0, self._next - now)
        self._next = max(now, self._next) + tokens / self._per_second

        if delay:
            await self.sleep(delay)


def build_embedder(
    settings: Settings,
    model: str | None = None,
    dims: int | None = None,
) -> Embedder | None:
    """Build the configured embedding provider."""

    name = model or settings.embed_model
    size = dims if dims is not None else settings.embed_dims

    if name.startswith("local:"):
        return LocalEmbedder(name.removeprefix("local:"), size)

    key = settings.embed_api_key or settings.gemini_api_key

    if not key:
        return None

    return ApiEmbedder(
        settings.embed_base_url,
        key,
        name,
        size,
        batch=settings.embed_batch,
    )


async def missing(
    session: AsyncSession,
    embedder: Embedder,
    strategy: str,
    document_id: int | None = None,
) -> list[tuple[str, str]]:
    """Find distinct chunk texts that have no cached vector for this model."""

    cached = select(EmbeddingCache.sha256).where(
        EmbeddingCache.model == embedder.model,
        EmbeddingCache.dims == embedder.dims,
    )

    statement = (
        select(Chunk.sha256, func.min(Chunk.text))
        .where(
            Chunk.strategy == strategy,
            Chunk.kind != "parent",
            ~Chunk.sha256.in_(cached),
        )
        .group_by(Chunk.sha256)
        .order_by(func.min(Chunk.id))
    )

    if document_id is not None:
        statement = statement.where(Chunk.document_id == document_id)

    result = await session.execute(statement)
    return [(sha256, text) for sha256, text in result.all()]


async def embed_chunks(
    session: AsyncSession,
    embedder: Embedder,
    strategy: str,
    *,
    batch: int = 16,
    pace: TokenPace | None = None,
    limit: int = 0,
    document_id: int | None = None,
    progress: Callable[[int, int, int], None] | None = None,
) -> dict[str, int]:
    """Embed missing chunks and commit each batch to the cache."""

    todo = await missing(session, embedder, strategy, document_id)

    if limit > 0:
        todo = todo[:limit]

    embedded = 0
    tokens = 0
    batches = 0
    batch_size = max(1, batch)

    for start in range(0, len(todo), batch_size):
        group = todo[start : start + batch_size]

        group_tokens = [max(1, len(text) // 4) for _, text in group]
        token_count = sum(group_tokens)

        if pace is not None:
            await pace.wait(token_count)

        vectors = await embedder.embed([text for _, text in group])

        if len(vectors) != len(group):
            raise EmbeddingError("Embedder returned the wrong number of vectors.")

        rows = [
            {
                "sha256": sha256,
                "model": embedder.model,
                "dims": embedder.dims,
                "vector": vector,
            }
            for (sha256, _), vector in zip(group, vectors, strict=True)
        ]

        statement = insert(EmbeddingCache).values(rows)
        statement = statement.on_conflict_do_nothing(
            index_elements=[
                EmbeddingCache.sha256,
                EmbeddingCache.model,
                EmbeddingCache.dims,
            ]
        )
        statement = statement.returning(EmbeddingCache.sha256)

        result = await session.execute(statement)
        inserted_rows = result.scalars().all()
        await session.commit()

        embedded += len(inserted_rows)
        tokens += token_count
        batches += 1

        if progress is not None:
            progress(embedded, tokens, batches)

    return {
        "embedded": embedded,
        "tokens": tokens,
        "batches": batches,
    }


async def cache_counts(
    session: AsyncSession,
    embedder: Embedder,
    strategy: str,
) -> tuple[int, int, int]:
    """Return total, cached, and missing distinct chunk counts."""

    total_statement = select(func.count(func.distinct(Chunk.sha256))).where(
        Chunk.strategy == strategy,
        Chunk.kind != "parent",
    )

    cached_statement = (
        select(func.count(func.distinct(Chunk.sha256)))
        .select_from(Chunk)
        .join(
            EmbeddingCache,
            (Chunk.sha256 == EmbeddingCache.sha256)
            & (EmbeddingCache.model == embedder.model)
            & (EmbeddingCache.dims == embedder.dims),
        )
        .where(
            Chunk.strategy == strategy,
            Chunk.kind != "parent",
        )
    )

    total = await session.scalar(total_statement) or 0
    cached = await session.scalar(cached_statement) or 0

    return total, cached, total - cached
