"""Report statistics and reproducible spot checks for persisted chunks."""

import argparse
import asyncio
from collections import defaultdict
from statistics import mean, median

from sqlalchemy import select

from cycloneready.config import get_settings
from cycloneready.db.chunks import ChunkRepository
from cycloneready.db.models import Chunk, Document
from cycloneready.db.session import make_engine, make_sessionmaker

LOCAL_DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5433/app"  # pragma: allowlist secret

SEED = 11
SAMPLE_SIZE = 5


def assess_questionability(text: str, kind: str) -> str:
    """Flag possible chunk-quality issues for manual review."""
    flags = []
    stripped = text.strip()

    if stripped and stripped[0].islower():
        flags.append("starts mid-sentence")
    if stripped and stripped[-1].isalnum():
        flags.append("may end mid-sentence")
    if kind == "table":
        flags.append("table: verify header and row context")
    if text.count("|") >= 6:
        flags.append("table-like layout")

    words = text.split()
    if words:
        short_words = sum(len(word.strip("|.,:;()")) == 1 for word in words)
        if short_words / len(words) > 0.15:
            flags.append("possible PDF/OCR extraction noise")

    return "; ".join(flags) if flags else "No obvious heuristic flags; manual review still required"


def print_histogram(tokens: list[int], target: int) -> None:
    """Print persisted chunk counts in 50-token bands."""
    print("  Token range | Chunks")
    for start in range(0, target, 50):
        end = min(start + 49, target - 1)
        count = sum(start <= value <= end for value in tokens)
        print(f"  {f'{start}-{end}':>11} | {count}")

    count = sum(value >= target for value in tokens)
    print(f"  {f'{target}+':>11} | {count}")


async def main(
    local: bool,
    fixed_target: int,
    structure_target: int,
    spot: int,
    selected_strategy: str | None,
) -> None:
    settings = get_settings()
    database_url = LOCAL_DATABASE_URL if local else settings.database_url
    engine = make_engine(settings.model_copy(update={"database_url": database_url}))
    sessionmaker = make_sessionmaker(engine)

    try:
        async with sessionmaker() as session:
            result = await session.execute(
                select(Chunk, Document)
                .join(Document, Chunk.document_id == Document.id)
                .where(Document.doc_type == "pdf")
                .order_by(Chunk.document_id, Chunk.ordinal)
            )
            entries = list(result.all())

            repository = ChunkRepository(session)

            print(f"PDF documents with persisted chunks: {len({doc.id for _, doc in entries})}")
            print(f"Persisted chunk rows: {len(entries)}")
            print(f"Database: {'local Docker' if local else 'configured database'}")
            print(f"Sampling seed: {SEED}")

            strategies = (
                ("fixed", fixed_target),
                ("structure", structure_target),
            )
            if selected_strategy:
                strategies = tuple(item for item in strategies if item[0] == selected_strategy)

            for strategy, target in strategies:
                strategy_entries = [
                    (chunk, document) for chunk, document in entries if chunk.strategy == strategy
                ]

                if not strategy_entries:
                    print(f"\n{strategy.upper()}: no persisted chunks found")
                    continue

                chunks = [chunk for chunk, _ in strategy_entries]
                tokens = [chunk.tokens for chunk in chunks]

                print(f"\n{'=' * 65}")
                print(f"{strategy.upper()} — {len(chunks)} persisted chunks")
                print(f"Target: {target} tokens")
                print(f"Average: {mean(tokens):.1f}")
                print(f"Median: {median(tokens):.1f}")
                print(f"Minimum: {min(tokens)}")
                print(f"Maximum: {max(tokens)}")
                print(f"Over target: {sum(value > target for value in tokens)}")
                print(f"Under 20 tokens: {sum(value < 20 for value in tokens)}")
                print(f"Exact duplicate hashes: {len(chunks) - len({c.sha256 for c in chunks})}")

                by_document = defaultdict(list)
                titles = {}
                for chunk, document in strategy_entries:
                    by_document[document.id].append(chunk)
                    titles[document.id] = document.title

                print("\nDOCUMENT WITH MOST CHUNKS")
                largest_id = max(by_document, key=lambda doc_id: len(by_document[doc_id]))
                print(f"{titles[largest_id]}: {len(by_document[largest_id])} chunks")

                print("\nPER-DOCUMENT STATISTICS")
                for document_id, document_chunks in sorted(
                    by_document.items(),
                    key=lambda item: (-len(item[1]), titles[item[0]]),
                ):
                    oversized = sum(chunk.tokens > target for chunk in document_chunks)
                    print(
                        f"{titles[document_id]}: chunks={len(document_chunks)}, "
                        f"over_target={oversized}, "
                        f"max={max(chunk.tokens for chunk in document_chunks)}"
                    )

                print("\nTOKEN HISTOGRAM")
                print_histogram(tokens, target)

                samples = await repository.sample(
                    strategy,
                    limit=spot,
                    seed=SEED,
                    pdf_only=True,
                )

                print(f"\n{len(samples)} ITEMISED PERSISTED SPOT CHECKS")
                for number, chunk in enumerate(samples, start=1):
                    document = next(
                        doc for candidate, doc in strategy_entries if candidate.id == chunk.id
                    )
                    print(f"\n[{strategy.upper()}-{number}]")
                    print(f"Document: {document.title}")
                    print(f"Pages: {chunk.page_no}-{chunk.page_end}")
                    print(f"Section path: {' > '.join(chunk.headings or []) or '(none recorded)'}")
                    print(f"Kind: {chunk.kind}")
                    print(f"Tokens: {chunk.tokens}")
                    print(
                        f"Questionability flags: {assess_questionability(chunk.text, chunk.kind)}"
                    )
                    print("Text:")
                    print(chunk.text)

    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--local",
        action="store_true",
        help="Use the local Docker database used by chunk_local_corpus.py",
    )
    parser.add_argument("--fixed-target", type=int, default=400)
    parser.add_argument("--structure-target", type=int, default=400)
    parser.add_argument(
        "--spot",
        type=int,
        default=SAMPLE_SIZE,
        help="Number of repeatable persisted samples per selected strategy",
    )
    parser.add_argument(
        "--strategy",
        choices=("fixed", "structure"),
        help="Report only this strategy; default reports both",
    )
    args = parser.parse_args()

    if args.spot < 1:
        parser.error("--spot must be at least 1")
    if args.fixed_target < 1 or args.structure_target < 1:
        parser.error("chunk targets must be at least 1")

    asyncio.run(
        main(
            args.local,
            args.fixed_target,
            args.structure_target,
            args.spot,
            args.strategy,
        )
    )
