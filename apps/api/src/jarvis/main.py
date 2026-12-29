"""Application factory. Run with `python -m jarvis` (or `uvicorn jarvis.main:create_app --factory`)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from jarvis.core import telemetry
from jarvis.core.config import Settings, __version__, get_settings
from jarvis.core.errors import install_error_handlers
from jarvis.core.logging import configure_logging, get_logger
from jarvis.core.middleware import RequestContextMiddleware
from jarvis.core.redis import RateLimiter, create_redis
from jarvis.db.session import Database
from jarvis.modules.activity.router import router as activity_router
from jarvis.modules.agents.orchestrator import deps_from_state, sweeper
from jarvis.modules.agents.router import router as agents_router
from jarvis.modules.auth.router import router as auth_router
from jarvis.modules.career import service as career
from jarvis.modules.career.boards import close_pool as close_boards_http
from jarvis.modules.career.router import router as career_router
from jarvis.modules.commerce import service as commerce
from jarvis.modules.commerce.mcp import close_pool as close_swiggy_http
from jarvis.modules.commerce.router import router as commerce_router
from jarvis.modules.computer import service as computer
from jarvis.modules.computer.router import router as computer_router
from jarvis.modules.conversations.router import router as conversations_router
from jarvis.modules.devices.router import router as devices_router
from jarvis.modules.finance.router import router as finance_router
from jarvis.modules.forge import engine as forge_engine
from jarvis.modules.forge.router import router as forge_router
from jarvis.modules.github import service as github
from jarvis.modules.github.client import close_shared as close_github_http
from jarvis.modules.github.router import router as github_router
from jarvis.modules.health.router import router as health_router
from jarvis.modules.llm.router import router as llm_router
from jarvis.modules.mail import service as mail
from jarvis.modules.mail.router import router as mail_router
from jarvis.modules.memory.embeddings import make_embedder
from jarvis.modules.memory.router import router as memory_router
from jarvis.modules.notifications.router import router as notifications_router
from jarvis.modules.proactive import service as proactive
from jarvis.modules.proactive.router import router as proactive_router
from jarvis.modules.productivity import service as productivity
from jarvis.modules.productivity.router import router as productivity_router
from jarvis.modules.research import service as research
from jarvis.modules.research.router import router as research_router
from jarvis.modules.research.sources import close_pool as close_research_http
from jarvis.modules.settings.router import router as settings_router
from jarvis.modules.system.router import router as system_router
from jarvis.modules.voice.engines import VoiceService
from jarvis.modules.voice.router import router as voice_router
from jarvis.modules.workspace import events as workspace_events
from jarvis.modules.workspace.router import router as workspace_router

API_V1 = "/api/v1"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    log = get_logger("jarvis")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        app.state.db = Database(settings.effective_database_url)
        app.state.redis = create_redis(settings.redis_url.get_secret_value())
        app.state.rate_limiter = RateLimiter(app.state.redis)
        app.state.voice = VoiceService.from_settings(settings)
        app.state.embedder = make_embedder(settings)
        app.state.background_tasks = set()
        app.state.voice.start()
        app.state.agent_locks = {}
        # Durable agent runs: resume work left by a crashed or restarted worker, then keep sweeping.
        app.state.sweeper = asyncio.create_task(sweeper(app.state, lambda: deps_from_state(app.state)))
        # Forge builds are durable the same way (ADR 0010).
        app.state.forge_sweeper = asyncio.create_task(
            forge_engine.sweeper(app.state, lambda: deps_from_state(app.state))
        )
        # Computer use (ADR 0011): off per owner until turned on; idle sessions close their browser.
        computer.configure(settings)
        app.state.computer_sweeper = asyncio.create_task(computer.idle_sweeper(app.state.db))
        # Gmail (ADR 0012): due follow-up reminders become notifications.
        mail.configure(settings)
        github.configure(settings)  # ADR 0013: agent tools use the app's settings
        commerce.configure(settings)  # ADR 0015
        career.configure(settings)  # ADR 0016
        research.configure(settings)  # ADR 0017
        productivity.configure(settings)  # ADR 0017
        app.state.mail_sweeper = asyncio.create_task(
            mail.follow_up_sweeper(app.state.db, settings.mail_sweep_seconds)
        )
        # Reminders and the automations the owner turned on (all off by default) become notifications.
        app.state.productivity_sweeper = asyncio.create_task(
            productivity.sweeper(app.state.db, settings.productivity_sweep_seconds)
        )
        # Background intelligence (ADR 0019): the owner's monitors, all created switched off.
        app.state.proactive_sweeper = asyncio.create_task(
            proactive.sweeper(app.state.db, settings, settings.proactive_sweep_seconds)
        )
        workspace_events.hub().start(settings.redis_url.get_secret_value())
        log.info("startup", version=__version__, env=settings.env.value)
        try:
            yield
        finally:
            await workspace_events.hub().stop()
            for sweep in (
                app.state.sweeper,
                app.state.forge_sweeper,
                app.state.computer_sweeper,
                app.state.mail_sweeper,
                app.state.productivity_sweeper,
                app.state.proactive_sweeper,
            ):
                sweep.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await sweep
            pending = list(app.state.background_tasks)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            await computer.state().browser.close_all()
            await app.state.voice.stop()
            await close_github_http()
            await close_swiggy_http()
            await close_boards_http()
            await close_research_http()
            await app.state.redis.aclose()
            await app.state.db.dispose()
            log.info("shutdown")

    app = FastAPI(
        title="JARVIS API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )
    install_error_handlers(app)
    telemetry.configure(settings)
    telemetry.instrument(app)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        )
    app.add_middleware(RequestContextMiddleware)

    v1 = APIRouter(prefix=API_V1)
    v1.include_router(auth_router)
    v1.include_router(system_router)
    v1.include_router(activity_router)
    v1.include_router(notifications_router)
    v1.include_router(settings_router)
    v1.include_router(llm_router)
    v1.include_router(conversations_router)
    v1.include_router(voice_router)
    v1.include_router(memory_router)
    v1.include_router(agents_router)
    v1.include_router(workspace_router)
    v1.include_router(forge_router)
    v1.include_router(computer_router)
    v1.include_router(mail_router)
    v1.include_router(github_router)
    v1.include_router(finance_router)
    v1.include_router(commerce_router)
    v1.include_router(career_router)
    v1.include_router(research_router)
    v1.include_router(productivity_router)
    v1.include_router(devices_router)
    v1.include_router(proactive_router)
    app.include_router(v1)
    app.include_router(health_router)
    return app
