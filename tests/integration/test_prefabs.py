from uuid import UUID

import httpx
import pytest

pytestmark = pytest.mark.integration


async def _token(client: httpx.AsyncClient, email: str = "user@example.com") -> str:
    await client.post("/api/v1/auth/register", json={"email": email, "password": "password123"})
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": "password123"})
    assert login.status_code == 200
    return login.json()["access_token"]  # ty: ignore[unsound-return]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


CUSTOM_BODY = {
    "name": "My roll",
    "description": "custom template",
    "system": "generic",
    "template": "{count}d6kh{keep}+{mod}",
    "params": [
        {"name": "count", "min": 1, "max": 10, "default": 4},
        {"name": "keep", "min": 1, "max": 10, "default": 3},
        {"name": "mod", "min": -10, "max": 10, "default": 2},
    ],
}


async def test_system_prefabs_are_public(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/prefabs")

    assert response.status_code == 200
    items = response.json()["items"]
    assert {item["slug"] for item in items} == {"dnd.ability-score", "dnd.attack", "wod.pool", "fate.4df"}
    assert all(item["kind"] == "system" for item in items)


async def test_system_prefabs_can_be_filtered(client: httpx.AsyncClient) -> None:
    fate = await client.get("/api/v1/prefabs", params={"system": "fate"})
    assert [item["slug"] for item in fate.json()["items"]] == ["fate.4df"]

    custom = await client.get("/api/v1/prefabs", params={"kind": "custom"})
    assert custom.json()["items"] == []


async def test_system_prefab_by_slug(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/prefabs/dnd.attack")

    assert response.status_code == 200
    assert response.json()["slug"] == "dnd.attack"
    assert response.json()["params_schema"]["advantage"]["enum"] == ["none", "adv", "dis"]

    missing = await client.get("/api/v1/prefabs/no.such")
    assert missing.status_code == 404


async def test_custom_prefab_crud_and_visibility(client: httpx.AsyncClient) -> None:
    token = await _token(client)

    created = await client.post("/api/v1/prefabs", json=CUSTOM_BODY, headers=_auth(token))
    assert created.status_code == 201
    body = created.json()
    prefab_id = UUID(body["id"])
    assert body["kind"] == "custom"
    assert body["slug"] is None
    assert body["revision"] == 1

    listed = await client.get("/api/v1/prefabs", headers=_auth(token))
    assert any(item["id"] == str(prefab_id) for item in listed.json()["items"])

    anonymous = await client.get("/api/v1/prefabs")
    assert all(item["kind"] == "system" for item in anonymous.json()["items"])

    fetched = await client.get(f"/api/v1/prefabs/{prefab_id}", headers=_auth(token))
    assert fetched.status_code == 200

    stranger = await _token(client, "stranger@example.com")
    assert (await client.get(f"/api/v1/prefabs/{prefab_id}", headers=_auth(stranger))).status_code == 404
    assert (await client.get(f"/api/v1/prefabs/{prefab_id}")).status_code == 404

    patched = await client.patch(
        f"/api/v1/prefabs/{prefab_id}",
        json={"name": "Renamed", "params": CUSTOM_BODY["params"]},
        headers=_auth(token),
    )
    assert patched.status_code == 200
    assert patched.json()["revision"] == 2
    assert patched.json()["name"] == "Renamed"

    deleted = await client.delete(f"/api/v1/prefabs/{prefab_id}", headers=_auth(token))
    assert deleted.status_code == 204
    assert (await client.get(f"/api/v1/prefabs/{prefab_id}", headers=_auth(token))).status_code == 404


async def test_invalid_custom_prefab_is_rejected(client: httpx.AsyncClient) -> None:
    token = await _token(client)
    bad = {**CUSTOM_BODY, "params": [{"name": "count", "min": 5, "max": 1, "default": 3}]}

    response = await client.post("/api/v1/prefabs", json=bad, headers=_auth(token))

    assert response.status_code == 422
    assert response.json()["type"] == "urn:dice:error:validation-failed"


async def test_anonymous_system_prefab_roll(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/rolls",
        json={"prefab": "dnd.attack", "params": {"advantage": "adv", "modifier": 5}, "seed": 1},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] is None
    assert body["source"] == "prefab"
    assert body["notation"] is None
    assert body["prefab_slug"] == "dnd.attack"
    assert body["resolved_expression"] == "2d20kh1+5"
    assert body["params"] == {"advantage": "adv", "modifier": 5}


async def test_wod_prefab_extras(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/rolls",
        json={"prefab": "wod.pool", "params": {"dice": 10, "difficulty": 6}, "seed": 3},
    )

    assert response.status_code == 200
    payload = response.json()["result_payload"]
    assert payload["result"]["total"] == payload["extras"]["successes"]
    assert set(payload["extras"]) == {"successes", "ones", "botch"}


async def test_custom_prefab_roll_and_history_snapshot(client: httpx.AsyncClient) -> None:
    token = await _token(client)
    created = (await client.post("/api/v1/prefabs", json=CUSTOM_BODY, headers=_auth(token))).json()
    prefab_id = created["id"]

    rolled = await client.post(
        "/api/v1/rolls",
        json={"prefab": prefab_id, "params": {"count": 2, "keep": 1, "mod": -1}, "seed": 9},
        headers={**_auth(token), "Idempotency-Key": "k1"},
    )
    assert rolled.status_code == 201
    body = rolled.json()
    assert body["source"] == "prefab"
    assert body["prefab_slug"] == prefab_id
    assert body["resolved_expression"] == "2d6kh1-1"
    assert body["params"] == {"count": 2, "keep": 1, "mod": -1}

    await client.delete(f"/api/v1/prefabs/{prefab_id}", headers=_auth(token))

    history = await client.get("/api/v1/rolls", headers=_auth(token))
    item = history.json()["items"][0]
    assert item["prefab_slug"] == prefab_id
    assert item["resolved_expression"] == "2d6kh1-1"


async def test_custom_prefab_of_another_user_is_not_found(client: httpx.AsyncClient) -> None:
    owner = await _token(client, "owner@example.com")
    created = (await client.post("/api/v1/prefabs", json=CUSTOM_BODY, headers=_auth(owner))).json()
    stranger = await _token(client, "stranger@example.com")

    response = await client.post(
        "/api/v1/rolls",
        json={"prefab": created["id"], "params": {}},
        headers={**_auth(stranger), "Idempotency-Key": "k1"},
    )

    assert response.status_code == 404


async def test_prefab_parameter_errors_and_exclusive_source(client: httpx.AsyncClient) -> None:
    token = await _token(client)

    bad_param = await client.post("/api/v1/rolls", json={"prefab": "wod.pool", "params": {"dice": 51}})
    assert bad_param.status_code == 422
    assert bad_param.json()["type"] == "urn:dice:error:validation-failed"

    both = await client.post(
        "/api/v1/rolls",
        json={"notation": "1d6", "prefab": "dnd.attack"},
        headers={**_auth(token), "Idempotency-Key": "k2"},
    )
    assert both.status_code == 422
