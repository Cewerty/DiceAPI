import os
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from contextlib import suppress
from typing import cast

import httpx
import pytest
from dishka import AsyncContainer
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from dice_api.config import Settings
from dice_api.main import create_app
from dice_api.shared.redis import clear_cache


def _as_asyncpg(url: str) -> str:
    return url.replace("postgresql+psycopg2://", "postgresql+asyncpg://").replace(
        "postgresql://",
        "postgresql+asyncpg://",
    )


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    if (url := os.getenv("TEST_DATABASE_URL")) is not None:
        yield url
        return
    try:
        container = PostgresContainer("postgres:16-alpine")
        container.start()
    except Exception as exc:
        pytest.skip(f"Docker/Postgres is unavailable: {exc}")
    url = _as_asyncpg(container.get_connection_url())
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env={**os.environ, "DATABASE_URL": url},
        check=True,
        capture_output=True,
    )
    yield url
    container.stop()


@pytest.fixture(scope="session")
def redis_url() -> Iterator[str]:
    if (url := os.getenv("TEST_REDIS_URL")) is not None:
        yield url
        return
    try:
        container = RedisContainer("redis:7-alpine")
        container.start()
    except Exception as exc:
        pytest.skip(f"Docker/Redis is unavailable: {exc}")
    host = container.get_container_host_ip()
    port = container.get_exposed_port(6379)
    yield f"redis://{host}:{port}/0"
    container.stop()


@pytest.fixture
def settings(database_url: str, redis_url: str) -> Settings:
    return Settings(
        app_env="test",
        log_format="text",
        database_url=database_url,
        jwt_secret="integration-secret",
        redis_url=redis_url,
        rate_limit_anon_per_min=1000,
        rate_limit_user_per_min=1000,
        rate_limit_read_per_min=1000,
    )


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    container = cast("AsyncContainer", application.state.dishka_container)
    with suppress(Exception):
        await clear_cache()
    yield application
    with suppress(Exception):
        await clear_cache()
    engine = await container.get(AsyncEngine)
    async with engine.begin() as connection:
        await connection.execute(
            text("TRUNCATE TABLE idempotency_keys, rolls, refresh_tokens, users RESTART IDENTITY CASCADE"),
        )
    await container.close()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client
