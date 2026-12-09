from typing import cast

import httpx
import pytest
from dishka import AsyncContainer
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration


async def _token(client: httpx.AsyncClient) -> str:
    await client.post("/api/v1/auth/register", json={"email": "append@example.com", "password": "password123"})
    login = await client.post("/api/v1/auth/login", json={"email": "append@example.com", "password": "password123"})
    assert login.status_code == 200
    return login.json()["access_token"]  # ty: ignore[unsound-return]


async def test_rolls_reject_update_and_delete(client: httpx.AsyncClient, app: FastAPI) -> None:
    token = await _token(client)
    created = await client.post(
        "/api/v1/rolls",
        json={"notation": "1d6", "seed": 1},
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "append-1"},
    )
    assert created.status_code == 201
    roll_id = created.json()["id"]

    container = cast("AsyncContainer", app.state.dishka_container)
    engine = await container.get(AsyncEngine)
    with pytest.raises(DBAPIError):
        async with engine.begin() as connection:
            await connection.execute(text("UPDATE rolls SET seed = 2 WHERE id = :id"), {"id": roll_id})
    with pytest.raises(DBAPIError):
        async with engine.begin() as connection:
            await connection.execute(text("DELETE FROM rolls WHERE id = :id"), {"id": roll_id})
