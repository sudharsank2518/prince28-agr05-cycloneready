"""Copy PDF documents and pages from the configured source DB to local Docker DB.

The source database is read-only. Only the local Docker database is modified.
"""

import asyncio

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from cycloneready.config import get_settings
from cycloneready.db.models import Document, Page
from cycloneready.db.url import to_asyncpg_url

LOCAL_DATABASE_URL = "postgresql+asyncpg://app:app@localhost:5433/app"  # pragma: allowlist secret -- local Docker DB only  # noqa: E501


async def main() -> None:
    settings = get_settings()

    source_url = to_asyncpg_url(settings.database_url)
    source_host = make_url(source_url).host
    target = make_url(LOCAL_DATABASE_URL)

    # Safety checks: never allow the destination to be a cloud database.
    if target.host not in {"localhost", "127.0.0.1"} or target.port != 5433:
        raise RuntimeError("Unsafe destination: expected local Docker PostgreSQL on port 5433.")

    if source_host in {"localhost", "127.0.0.1"}:
        raise RuntimeError("Source appears to be local. Refusing to copy.")

    print(f"Source host: {source_host}")
    print(f"Destination: {target.host}:{target.port}/{target.database}")

    source_engine = create_async_engine(source_url, pool_pre_ping=True)
    target_engine = create_async_engine(LOCAL_DATABASE_URL, pool_pre_ping=True)

    SourceSession = async_sessionmaker(source_engine, expire_on_commit=False)
    TargetSession = async_sessionmaker(target_engine, expire_on_commit=False)

    try:
        # Read the PDF documents and their pages from the source.
        async with SourceSession() as source:
            result = await source.execute(
                select(Document)
                .where(Document.doc_type == "pdf")
                .options(selectinload(Document.pages))
                .order_by(Document.external_id)
            )
            source_documents = list(result.scalars().unique())

        print(f"PDF documents found at source: {len(source_documents)}")

        if not source_documents:
            print("No PDF documents found. Nothing to copy.")
            return

        copied_documents = 0
        copied_pages = 0
        skipped_documents = 0

        # Insert into the local database in one transaction.
        async with TargetSession() as target_session, target_session.begin():
            existing_result = await target_session.execute(
                select(Document.external_id).where(Document.doc_type == "pdf")
            )
            existing_ids = set(existing_result.scalars())

            for source_doc in source_documents:
                if source_doc.external_id in existing_ids:
                    print(f"Skipping existing document: {source_doc.external_id}")
                    skipped_documents += 1
                    continue

                local_doc = Document(
                    external_id=source_doc.external_id,
                    title=source_doc.title,
                    document=source_doc.document,
                    source_url=source_doc.source_url,
                    licence=source_doc.licence,
                    doc_type=source_doc.doc_type,
                    published_on=source_doc.published_on,
                    sha256=source_doc.sha256,
                    metadata_=source_doc.metadata_ or {},
                )

                target_session.add(local_doc)
                await target_session.flush()

                local_pages = [
                    Page(
                        document_id=local_doc.id,
                        page_no=page.page_no,
                        text=page.text,
                        headings=page.headings or [],
                    )
                    for page in source_doc.pages
                ]

                target_session.add_all(local_pages)
                copied_documents += 1
                copied_pages += len(local_pages)

                print(f"Copied {source_doc.external_id}: {len(local_pages)} pages")

        print("\nTransfer summary")
        print(f"Documents copied: {copied_documents}")
        print(f"Pages copied: {copied_pages}")
        print(f"Documents skipped: {skipped_documents}")

    finally:
        await source_engine.dispose()
        await target_engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
