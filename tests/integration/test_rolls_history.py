import asyncio
from datetime import timedelta
from typing import cast
from uuid import UUID

import httpx
import pytest
from dishka import AsyncContainer
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dice_api.rolls.models import IdempotencyKey
from dice_api.rolls.repository import hash_request
from dice_api.rolls.schemas import RollRequest
from dice_api.shared.time import utcnow

pytestmark = pytest.mark.integration


async def _token(client: httpx.AsyncClient, email: str = "user@example.com") -> str:
    await client.post("/api/v1/auth/register", json={"email": email, "password": "password123"})
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": "password123"})
    assert login.status_code == 200
    return login.json()["access_token"]  # ty: ignore[unsound-return]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _roll(
    client: httpx.AsyncClient,
    token: str,
    key: str,
    notation: str = "1d20",
    seed: int | None = None,
) -> httpx.Response:
    body: dict[str, object] = {"notation": notation}
    if seed is not None:
        body["seed"] = seed
    return await client.post(
        "/api/v1/rolls",
        json=body,
        headers={**_auth(token), "Idempotency-Key": key},
    )


async def _history(client: httpx.AsyncClient, token: str, **params: str) -> httpx.Response:
    return await client.get("/api/v1/rolls", headers=_auth(token), params=params)


async def test_history_requires_auth(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/rolls")
    assert response.status_code == 401
    assert response.json()["type"] == "urn:dice:error:authentication-required"


async def test_authenticated_roll_requires_idempotency_key(client: httpx.AsyncClient) -> None:
    token = await _token(client)

    response = await client.post("/api/v1/rolls", json={"notation": "1d20"}, headers=_auth(token))

    assert response.status_code == 400
    assert response.json()["type"] == "urn:dice:error:invalid-idempotency-key"


async def test_idempotent_roll_is_stored_and_replayed(client: httpx.AsyncClient) -> None:
    token = await _token(client)

    created = await _roll(client, token, "key-1", "4d6kh3+2", seed=12345)
    assert created.status_code == 201
    body = created.json()
    assert body["id"] is not None
    assert created.headers["Location"] == f"/api/v1/rolls/{body['id']}"

    replayed = await _roll(client, token, "key-1", "4d6kh3+2", seed=12345)
    assert replayed.status_code == 200
    assert replayed.headers["Idempotency-Replayed"] == "true"
    assert replayed.json() == body

    history = await _history(client, token)
    assert history.status_code == 200
    assert len(history.json()["items"]) == 1

    stored = await client.get(f"/api/v1/rolls/{body['id']}", headers=_auth(token))
    assert stored.status_code == 200
    assert stored.json()["result_payload"] == body["result_payload"]


async def test_same_key_with_other_payload_conflicts(client: httpx.AsyncClient) -> None:
    token = await _token(client)
    await _roll(client, token, "key-1", "1d6", seed=1)

    response = await _roll(client, token, "key-1", "1d8", seed=1)

    assert response.status_code == 409
    assert response.json()["type"] == "urn:dice:error:idempotency-payload-mismatch"


async def test_failed_roll_does_not_reserve_key(client: httpx.AsyncClient) -> None:
    token = await _token(client)

    failed = await _roll(client, token, "key-1", "1000000000d6")
    assert failed.status_code == 422

    retried = await _roll(client, token, "key-1", "1d6", seed=1)
    assert retried.status_code == 201


async def test_anonymous_roll_has_no_id_and_no_audit(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/rolls", json={"notation": "1d20", "seed": 1})

    assert response.status_code == 200
    assert response.json()["id"] is None


async def test_history_pagination_and_filters(client: httpx.AsyncClient) -> None:
    token = await _token(client)
    ids = []
    for index, notation in enumerate(["1d6", "1d8", "1d10"]):
        response = await _roll(client, token, f"key-{index}", notation, seed=index)
        ids.append(response.json()["id"])

    first_page = await _history(client, token, limit="2")
    assert first_page.status_code == 200
    body = first_page.json()
    assert [item["id"] for item in body["items"]] == [ids[2], ids[1]]
    assert body["next_cursor"] is not None

    second_page = await _history(client, token, limit="2", cursor=body["next_cursor"])
    assert [item["id"] for item in second_page.json()["items"]] == [ids[0]]
    assert second_page.json()["next_cursor"] is None

    mismatch = await _history(client, token, limit="2", cursor=body["next_cursor"], source="prefab")
    assert mismatch.status_code == 400
    assert mismatch.json()["type"] == "urn:dice:error:invalid-cursor"

    ascending = await _history(client, token, sort="created_at")
    assert [item["id"] for item in ascending.json()["items"]] == ids

    filtered = await _history(client, token, source="notation")
    assert len(filtered.json()["items"]) == 3


async def test_foreign_roll_is_not_found(client: httpx.AsyncClient) -> None:
    owner = await _token(client, "owner@example.com")
    roll = (await _roll(client, owner, "key-1")).json()
    stranger = await _token(client, "stranger@example.com")

    response = await client.get(f"/api/v1/rolls/{roll['id']}", headers=_auth(stranger))

    assert response.status_code == 404
    assert response.json()["type"] == "urn:dice:error:not-found"


async def test_in_flight_key_returns_409(client: httpx.AsyncClient, app: FastAPI) -> None:
    token = await _token(client)
    me = await client.get("/api/v1/users/me", headers=_auth(token))
    user_id = UUID(me.json()["id"])
    body = RollRequest(notation="1d20", seed=1)
    container = cast("AsyncContainer", app.state.dishka_container)
    factory = await container.get(async_sessionmaker[AsyncSession])
    async with factory() as session:
        session.add(
            IdempotencyKey(
                user_id=user_id,
                key="in-flight",
                request_hash=hash_request(body),
            ),
        )
        await session.commit()

    response = await _roll(client, token, "in-flight", "1d20", seed=1)

    assert response.status_code == 409
    assert response.json()["type"] == "urn:dice:error:idempotency-in-progress"
    assert "Retry-After" in response.headers


async def test_stale_in_flight_key_is_reclaimed(client: httpx.AsyncClient, app: FastAPI) -> None:
    token = await _token(client)
    me = await client.get("/api/v1/users/me", headers=_auth(token))
    user_id = UUID(me.json()["id"])
    body = RollRequest(notation="1d20", seed=2)
    container = cast("AsyncContainer", app.state.dishka_container)
    factory = await container.get(async_sessionmaker[AsyncSession])
    async with factory() as session:
        session.add(
            IdempotencyKey(
                user_id=user_id,
                key="stale",
                request_hash=hash_request(body),
                created_at=utcnow() - timedelta(seconds=120),
            ),
        )
        await session.commit()

    response = await _roll(client, token, "stale", "1d20", seed=2)

    assert response.status_code == 201


async def test_concurrent_same_key_rolls_once(client: httpx.AsyncClient) -> None:
    token = await _token(client)

    responses = await asyncio.gather(
        _roll(client, token, "race", "1d20", seed=7),
        _roll(client, token, "race", "1d20", seed=7),
    )

    statuses = sorted(response.status_code for response in responses)
    assert statuses.count(201) == 1
    assert next(status for status in statuses if status != 201) in (200, 409)
    history = await _history(client, token)
    assert len(history.json()["items"]) == 1
