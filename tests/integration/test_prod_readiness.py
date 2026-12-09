from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any, cast

import httpx
import pytest
from dishka import AsyncContainer
from fastapi import FastAPI

from dice_api.config import Settings
from dice_api.main import create_app

pytestmark = pytest.mark.integration


@asynccontextmanager
async def _client(settings: Settings) -> AsyncGenerator[tuple[httpx.AsyncClient, FastAPI]]:
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, app
    await cast("AsyncContainer", app.state.dishka_container).close()


def _settings(base: Settings, **overrides: Any) -> Settings:
    return base.model_copy(update=overrides)


async def _token(client: httpx.AsyncClient, email: str = "user@example.com") -> str:
    await client.post("/api/v1/auth/register", json={"email": email, "password": "password123"})
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": "password123"})
    assert login.status_code == 200
    return login.json()["access_token"]  # ty: ignore[unsound-return]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_ready_reports_healthy_dependencies(client: httpx.AsyncClient) -> None:
    response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_ready_reports_postgres_failure(settings: Settings) -> None:
    failing = _settings(settings, database_url="postgresql+asyncpg://postgres@127.0.0.1:1/dice")
    async with _client(failing) as (client, _app):
        response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["failed"] == ["postgres"]


async def test_ready_reports_redis_failure(settings: Settings) -> None:
    failing = _settings(settings, redis_url="redis://127.0.0.1:1/0")
    async with _client(failing) as (client, _app):
        ready = await client.get("/health/ready")
        roll = await client.post("/api/v1/rolls", json={"notation": "1d20", "seed": 1})

    assert ready.status_code == 503
    assert ready.json()["failed"] == ["redis"]
    assert roll.status_code == 200  # cache/rate-limit fail open


async def test_anonymous_rate_limit(settings: Settings) -> None:
    failing = _settings(settings, rate_limit_anon_per_min=1)
    async with _client(failing) as (limited, _app):
        first = await limited.post("/api/v1/rolls", json={"notation": "1d6", "seed": 1})
        second = await limited.post("/api/v1/rolls", json={"notation": "1d6", "seed": 2})

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["type"] == "urn:dice:error:rate-limit-exceeded"
    assert "Retry-After" in second.headers


async def test_auth_rate_limit(settings: Settings) -> None:
    limited = _settings(settings, rate_limit_auth_per_min=1)
    async with _client(limited) as (client, _app):
        registered = await client.post(
            "/api/v1/auth/register",
            json={"email": "limited@example.com", "password": "password123"},
        )
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "limited@example.com", "password": "password123"},
        )

    assert registered.status_code == 201
    assert login.status_code == 429
    assert login.json()["type"] == "urn:dice:error:rate-limit-exceeded"


async def test_prefab_write_rate_limit(settings: Settings) -> None:
    limited = _settings(settings, rate_limit_prefab_write_per_min=1)
    body = {"name": "limited", "template": "1d6", "params": []}
    async with _client(limited) as (client, _app):
        token = await _token(client, "prefab-limit@example.com")
        first = await client.post("/api/v1/prefabs", json=body, headers=_auth(token))
        second = await client.post("/api/v1/prefabs", json=body, headers=_auth(token))

    assert first.status_code == 201
    assert second.status_code == 429
    assert second.json()["type"] == "urn:dice:error:rate-limit-exceeded"


async def test_anonymous_seeded_roll_is_cached(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = {"notation": "4d6kh3", "seed": 123}
    first = await client.post("/api/v1/rolls", json=body)
    assert first.status_code == 200

    def boom(*_args: object) -> None:
        raise AssertionError("roll must be served from cache")

    monkeypatch.setattr("dice_api.rolls.api.roll_notation", boom)
    second = await client.post("/api/v1/rolls", json=body)

    assert second.status_code == 200
    assert second.json() == first.json()


async def test_roll_detail_is_cached_and_user_scoped(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await _token(client)
    created = await client.post(
        "/api/v1/rolls",
        json={"notation": "1d20", "seed": 1},
        headers={**_auth(token), "Idempotency-Key": "cache-key"},
    )
    roll_id = created.json()["id"]
    first = await client.get(f"/api/v1/rolls/{roll_id}", headers=_auth(token))
    assert first.status_code == 200

    def boom(*_args: object) -> None:
        raise AssertionError("roll must be served from cache")

    monkeypatch.setattr("dice_api.rolls.repository.get_roll", boom)
    second = await client.get(f"/api/v1/rolls/{roll_id}", headers=_auth(token))

    assert second.status_code == 200
    assert second.json() == first.json()
