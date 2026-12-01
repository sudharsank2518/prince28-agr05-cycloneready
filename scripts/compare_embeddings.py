"""Compare embedding models using the Day 12 retrieval evaluation set."""

import argparse
import asyncio
import json
import time
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from cycloneready.config import get_settings
from cycloneready.db.models import Chunk, Document, EmbeddingCache
from cycloneready.ingest.embed import build_embedder, cosine

LOCAL_DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5433/app"  # pragma: allowlist secret -- local Docker DB only  # noqa: E501
EVAL_FILE = Path("eval/retrieval_set.jsonl")

DEFAULT_MODELS = [
    "local:BAAI/bge-base-en-v1.5",
    "gemini-embedding-001",
]


def load_questions() -> list[dict]:
    """Load and validate the retrieval evaluation set."""

    questions = [
        json.loads(line)
        for line in EVAL_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    if len(questions) != 10:
        raise ValueError(f"Expected 10 evaluation questions, found {len(questions)}.")

    for question in questions:
        if not isinstance(question.get("expected"), list):
            raise ValueError(f"Invalid expected field in {question['id']}.")

    return questions


def is_relevant(
    result: dict,
    expected: list[dict],
) -> bool:
    """Check whether a result matches an expected document and page."""

    return any(
        result["document"] == target["document"]
        and result["page_no"] <= target["page"] <= result["page_end"]
        for target in expected
    )


async def evaluate_model(
    model_name: str,
    settings,
    questions: list[dict],
    strategy: str,
) -> None:
    """Evaluate one model against the cached local corpus."""

    print(f"\n{'=' * 65}")
    print(f"MODEL: {model_name}")
    print("=" * 65)

    engine = create_async_engine(LOCAL_DATABASE_URL, pool_pre_ping=True)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    embedder = None

    try:
        embedder = build_embedder(settings, model=model_name)

        if embedder is None:
            print("SKIPPED: No embedding API key configured.")
            return

        async with Session() as session:
            statement = (
                select(
                    Chunk.id,
                    Chunk.sha256,
                    Chunk.page_no,
                    Chunk.page_end,
                    Document.external_id,
                    EmbeddingCache.vector,
                )
                .join(Document, Chunk.document_id == Document.id)
                .join(
                    EmbeddingCache,
                    (Chunk.sha256 == EmbeddingCache.sha256)
                    & (EmbeddingCache.model == embedder.model)
                    & (EmbeddingCache.dims == embedder.dims),
                )
                .where(
                    Chunk.strategy == strategy,
                    Chunk.parent_id.is_(None),
                )
            )

            rows = (await session.execute(statement)).all()

        if not rows:
            print("SKIPPED: No cached vectors found for this model.")
            return

        vectors = [
            {
                "id": row.id,
                "sha256": row.sha256,
                "document": row.external_id,
                "page_no": row.page_no,
                "page_end": row.page_end,
                "vector": list(row.vector),
            }
            for row in rows
        ]

        # Count all unique chunks independently of the selected model.
        async with Session() as count_session:
            count_statement = (
                select(Chunk.sha256)
                .where(
                    Chunk.strategy == strategy,
                    Chunk.parent_id.is_(None),
                )
                .distinct()
            )
            total_chunks = len((await count_session.execute(count_statement)).all())

        cached_chunks = len({item["sha256"] for item in vectors})
        coverage = cached_chunks / total_chunks if total_chunks else 0.0
        memory_bytes = cached_chunks * embedder.dims * 4

        print(f"Model: {embedder.model}")
        print(f"Dimensions: {embedder.dims}")
        print(f"Chunk strategy: {strategy}")
        print(f"Unique corpus chunks: {total_chunks}")
        print(f"Cached chunks: {cached_chunks}")
        print(f"Cache coverage: {coverage:.1%}")
        print(f"Estimated vector memory: {memory_bytes / (1024**2):.2f} MiB")

        if cached_chunks < total_chunks:
            print("WARNING: Partial cache; retrieval scores are coverage-limited.")

        # Generate query vectors in one batch.
        query_texts = [item["question"] for item in questions]
        query_started = time.perf_counter()
        query_vectors = await embedder.embed(query_texts, query=True)
        query_elapsed = time.perf_counter() - query_started

        if len(query_vectors) != len(questions):
            raise RuntimeError("Query embedding count does not match question count.")

        answerable = []
        unanswerable = []
        retrieval_times = []

        for question, query_vector in zip(
            questions,
            query_vectors,
            strict=True,
        ):
            started = time.perf_counter()

            ranked = sorted(
                (
                    {
                        "document": item["document"],
                        "page_no": item["page_no"],
                        "page_end": item["page_end"],
                        "score": cosine(query_vector, item["vector"]),
                    }
                    for item in vectors
                ),
                key=lambda item: item["score"],
                reverse=True,
            )[:5]

            retrieval_times.append(time.perf_counter() - started)

            expected = question["expected"]
            covered = any(
                any(
                    item["document"] == target["document"]
                    and item["page_no"] <= target["page"] <= item["page_end"]
                    for item in vectors
                )
                for target in expected
            )

            if not expected:
                unanswerable.append(
                    {
                        "id": question["id"],
                        "top_score": ranked[0]["score"] if ranked else None,
                        "top_document": ranked[0]["document"] if ranked else None,
                    }
                )
                continue

            first_relevant_rank = next(
                (rank for rank, item in enumerate(ranked, start=1) if is_relevant(item, expected)),
                None,
            )

            answerable.append(
                {
                    "id": question["id"],
                    "hit": first_relevant_rank is not None,
                    "mrr": (1.0 / first_relevant_rank if first_relevant_rank is not None else 0.0),
                    "expected_covered": covered,
                    "first_relevant_rank": first_relevant_rank,
                    "top_score": ranked[0]["score"] if ranked else None,
                }
            )

        def metrics(items: list[dict]) -> tuple[float, float]:
            if not items:
                return 0.0, 0.0

            hit = sum(item["hit"] for item in items) / len(items)
            mrr = sum(item["mrr"] for item in items) / len(items)
            return hit, mrr

        hit_all, mrr_all = metrics(answerable)
        covered_items = [item for item in answerable if item["expected_covered"]]
        hit_covered, mrr_covered = metrics(covered_items)

        print("\nANSWERABLE QUESTIONS")
        print("--------------------")
        print(f"Questions: {len(answerable)}")
        print(f"Expected targets covered: {len(covered_items)}/{len(answerable)}")
        print(f"Hit@5 (all answerable): {hit_all:.3f}")
        print(f"MRR (all answerable): {mrr_all:.3f}")
        print(f"Hit@5 (covered targets): {hit_covered:.3f}")
        print(f"MRR (covered targets): {mrr_covered:.3f}")

        for item in answerable:
            print(
                f"{item['id']}: hit={item['hit']} "
                f"rank={item['first_relevant_rank']} "
                f"target_covered={item['expected_covered']} "
                f"top_score={item['top_score']:.4f}"
            )

        print("\nUNANSWERABLE QUESTIONS")
        print("----------------------")
        print(f"Questions: {len(unanswerable)}")

        for item in unanswerable:
            print(
                f"{item['id']}: top_score={item['top_score']:.4f}"
                if item["top_score"] is not None
                else f"{item['id']}: no results"
            )

        print("\nLATENCY")
        print("-------")
        print(f"Query embedding total: {query_elapsed * 1000:.2f} ms")
        print(f"Average query embedding: {query_elapsed * 1000 / len(questions):.2f} ms")
        print(f"Average retrieval: {sum(retrieval_times) * 1000 / len(retrieval_times):.2f} ms")

        print("\nINTERPRETATION")
        print("--------------")
        if coverage < 1.0:
            print("Do not compare this model's all-question score directly")
            print("with a model that has complete corpus coverage.")
        else:
            print("Full corpus cache is available for this model.")

        if unanswerable:
            print(
                "Unanswerable top scores are retrieval observations, "
                "not proof of a safe refusal threshold."
            )

    except Exception as exc:
        print(f"MODEL EVALUATION FAILED: {type(exc).__name__}: {exc}")

    finally:
        if embedder is not None:
            close = getattr(embedder, "aclose", None)
            if close is not None:
                await close()

        await engine.dispose()


async def main(models: list[str], strategy: str) -> None:
    settings = get_settings()
    questions = load_questions()

    print("CYCLONEREADY — DAY 12 EMBEDDING COMPARISON")
    print("------------------------------------------")
    print(f"Evaluation questions: {len(questions)}")
    print(f"Answerable: {sum(bool(q['expected']) for q in questions)}")
    print(f"Unanswerable: {sum(not q['expected'] for q in questions)}")
    print(f"Chunk strategy: {strategy}")

    for model in models:
        await evaluate_model(model, settings, questions, strategy)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--models",
        nargs="+",
        default=DEFAULT_MODELS,
        help="Models to compare.",
    )
    parser.add_argument(
        "--strategy",
        choices=["fixed", "structure"],
        default="structure",
        help="Chunking strategy to evaluate.",
    )
    args = parser.parse_args()

    asyncio.run(main(args.models, args.strategy))
