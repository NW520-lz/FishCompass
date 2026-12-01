"""FastAPI application factory, lifespan scheduler, and SPA fallback serving."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.adapters.copywriter_base import CopywriterAdapter
from app.api_errors import install_error_handlers
from app.config import Settings
from app.db import init_db
from app.db_lock import lock_db
from app.routers import collections, drafts, listings, models, opportunities, samples, v1
from app.services.capture_service import prepare_capture, record_capture_failure
from app.services.draft_service import prepare_draft
from app.services.import_service import prepare_import, record_import_failure
from app.services.jobs_service import JobQueue
from app.services.scheduler_service import run_capture_scheduler_tick, run_scheduler_tick

logger = logging.getLogger(__name__)


async def _scheduler_loop(settings: Settings, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.to_thread(run_capture_scheduler_tick, settings.db_path, settings=settings)
        except Exception:
            logger.exception("Scheduled v1 capture tick failed unexpectedly")
        try:
            await asyncio.to_thread(run_scheduler_tick, settings.db_path, settings.fixtures_dir)
        except Exception:
            logger.exception("Scheduled prototype collection tick failed unexpectedly")
        try:
            await asyncio.wait_for(stop.wait(), timeout=max(5, settings.scheduler_poll_seconds))
        except TimeoutError:
            continue


def create_app(settings: Settings | None = None, *, copywriter: CopywriterAdapter | None = None) -> FastAPI:
    app_settings = settings or Settings()
    jobs = JobQueue(app_settings.db_path)
    jobs.register("generate_draft", partial(prepare_draft, app_settings.db_path, copywriter=copywriter))
    jobs.register("import", partial(prepare_import, app_settings.db_path), on_failure=record_import_failure)
    jobs.register(
        "capture", partial(prepare_capture, app_settings.db_path, app_settings.fixtures_dir, settings=app_settings),
        on_failure=record_capture_failure,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        with lock_db(app_settings.db_path):
            init_db(
                app_settings.db_path,
                default_ai_base_url=app_settings.openai_base_url,
                default_ai_key=app_settings.openai_api_key,
                default_ai_model=app_settings.openai_model,
            )
            jobs.recover_interrupted()
            stop_jobs = asyncio.Event()
            jobs_task = asyncio.create_task(jobs.run(stop_jobs))
            stop_scheduler = asyncio.Event()
            scheduler_task: asyncio.Task | None = None
            if app_settings.enable_scheduler:
                scheduler_task = asyncio.create_task(_scheduler_loop(app_settings, stop_scheduler))
            try:
                yield
            finally:
                try:
                    if scheduler_task is not None:
                        stop_scheduler.set()
                        await scheduler_task
                finally:
                    stop_jobs.set()
                    await jobs_task

    app = FastAPI(
        title="FishCompass API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.state.jobs = jobs
    install_error_handlers(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(samples.router)
    app.include_router(models.router)
    app.include_router(opportunities.router)
    app.include_router(collections.router)
    app.include_router(drafts.router)
    app.include_router(listings.router)
    app.include_router(v1.router)
    app.include_router(collections.v1_router)

    dist_dir: Path = app_settings.frontend_dist_dir
    if dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        index_html = dist_dir / "index.html"

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            if full_path.startswith("api/") or full_path == "api":
                raise HTTPException(status_code=404, detail="API route not found")
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(dist_dir.resolve()):
                return FileResponse(str(candidate))
            if index_html.is_file():
                return FileResponse(str(index_html))
            raise HTTPException(status_code=404, detail="Frontend bundle not built")

    return app


app = create_app()
