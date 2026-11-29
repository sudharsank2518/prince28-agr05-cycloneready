"""App factory: build a fully wired FastAPI app from settings."""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from arq.worker import create_worker
from fastapi import APIRouter, FastAPI

from cycloneready.api.errors import register_error_handlers
from cycloneready.api.middleware import request_context
from cycloneready.api.routes import chat, cyclones, documents, health, ingest, llm
from cycloneready.config import Settings, get_settings
from cycloneready.db.session import make_engine, make_sessionmaker
from cycloneready.llm import create_llm_gateway
from cycloneready.llm.recorder import create_llm_recorder
from cycloneready.logging_setup import setup_logging

logger = logging.getLogger("cycloneready")


def _get_worker_settings():
    """Load worker settings only when the embedded worker is enabled."""
    from cycloneready.workers.main import WorkerSettings

    return WorkerSettings


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the CycloneReady application."""

    settings = settings or get_settings()
    setup_logging(settings.log_level)

    engine = make_engine(settings)
    sessionmaker = make_sessionmaker(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        worker = None
        worker_task = None

        try:
            if settings.worker_in_api:
                worker_settings = _get_worker_settings()

                logger.info("Starting embedded ARQ worker.")

                worker_started = asyncio.Event()

                async def on_worker_startup(ctx):
                    await worker_settings.on_startup(ctx)
                    worker_started.set()

                worker = create_worker(
                    worker_settings,
                    handle_signals=False,
                    on_startup=on_worker_startup,
                )

                worker_task = asyncio.create_task(worker.async_run())
                startup_task = asyncio.create_task(worker_started.wait())

                done, _ = await asyncio.wait(
                    {worker_task, startup_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )

                if worker_task in done:
                    startup_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await startup_task
                    await worker_task
                    raise RuntimeError("ARQ worker exited before startup.")

                await startup_task

                if worker_task.done():
                    await worker_task
                    raise RuntimeError("ARQ worker exited during startup.")

                logger.info("Embedded ARQ worker started.")

            yield

        finally:
            try:
                if worker is not None:
                    logger.info("Stopping embedded ARQ worker.")
                    await worker.close()

                    if worker_task is not None and not worker_task.done():
                        with suppress(asyncio.CancelledError):
                            await worker_task

            finally:
                await engine.dispose()

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )

    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = sessionmaker

    app.state.llm_recorder = create_llm_recorder(sessionmaker)

    app.state.llm_gateway = create_llm_gateway(
        settings,
        recorder=app.state.llm_recorder,
    )

    prompt_path = settings.prompts_dir / "chat_system_v1.md"
    app.state.system_prompt = prompt_path.read_text(encoding="utf-8")
    app.state.llm_gateway.system_prompt = app.state.system_prompt

    app.middleware("http")(request_context)
    register_error_handlers(app)

    v1 = APIRouter(prefix="/v1")
    v1.include_router(documents.router)
    v1.include_router(cyclones.router)
    v1.include_router(chat.router)
    v1.include_router(llm.router)
    v1.include_router(ingest.router)

    app.include_router(health.router)
    app.include_router(v1)

    return app
