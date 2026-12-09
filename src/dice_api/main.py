from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from typing import TYPE_CHECKING, Literal

import structlog
from dishka.integrations.fastapi import setup_dishka
from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from dice_api import __version__
from dice_api.auth.api import router as auth_router
from dice_api.config import Settings, get_settings
from dice_api.prefabs.api import router as prefabs_router
from dice_api.rolls.api import router as rolls_router
from dice_api.rolls.cleanup import cleanup_idempotency_keys
from dice_api.shared.di import create_container
from dice_api.shared.errors import install_error_handlers
from dice_api.shared.logging import configure_logging
from dice_api.shared.middleware import RequestContextMiddleware
from dice_api.shared.redis import close_cache, redis_ready, setup_cache

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    from dishka import Provider

logger = structlog.get_logger()


class HealthLive(BaseModel):
    status: Literal["ok"]


class HealthReady(BaseModel):
    status: Literal["ok", "error"]
    failed: list[str] | None = None


def create_app(
    settings: Settings | None = None,
    providers: Sequence[Provider] = (),
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_format)
    setup_cache(settings.redis_url)
    container = create_container(settings, providers)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        logger.info("app_started", env=settings.app_env)
        session_factory = await container.get(async_sessionmaker[AsyncSession])
        cleanup_task = asyncio.create_task(
            cleanup_idempotency_keys(
                session_factory,
                settings.idempotency_ttl,
                settings.idempotency_inflight_ttl,
            ),
        )
        yield
        logger.info("graceful_shutdown")
        cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task
        await close_cache()
        await container.close()

    app = FastAPI(title="DiceAPI", version=__version__, lifespan=lifespan)
    setup_dishka(container, app)
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)

    @app.get("/health/live", tags=["health"], response_model=HealthLive)
    async def health_live() -> HealthLive:
        return HealthLive(status="ok")

    @app.get(
        "/health/ready",
        tags=["health"],
        responses={
            200: {"model": HealthReady},
            503: {"model": HealthReady},
        },
    )
    async def health_ready() -> Response:
        failed: list[str] = []
        try:
            async with asyncio.timeout(0.5):
                engine = await container.get(AsyncEngine)
                async with engine.connect() as connection:
                    await connection.execute(text("SELECT 1"))
        except Exception as exc:
            logger.warning("readiness_failed", dependency="postgres", error=type(exc).__name__)
            failed.append("postgres")
        if not await redis_ready():
            logger.warning("readiness_failed", dependency="redis")
            failed.append("redis")
        if failed:
            return JSONResponse({"status": "error", "failed": failed}, status_code=503)
        return JSONResponse({"status": "ok"})

    app.include_router(rolls_router)
    app.include_router(auth_router)
    app.include_router(prefabs_router)
    return app


app = create_app()
