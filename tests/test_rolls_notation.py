import httpx
import pytest


async def _roll(client: httpx.AsyncClient, body: dict[str, object]) -> httpx.Response:
    return await client.post("/api/v1/rolls", json=body)


async def test_anonymous_notation_roll(client: httpx.AsyncClient) -> None:
    response = await _roll(client, {"notation": "4d6kh3+2", "seed": 12345})

    assert response.status_code == 200
    body = response.json()
    assert body["id"] is None
    assert body["source"] == "notation"
    assert body["notation"] == "4d6kh3+2"
    assert body["resolved_expression"] == "4d6kh3+2"
    assert body["prefab_slug"] is None
    assert body["params"] == {}
    assert body["seed"] == 12345
    assert body["created_at"].endswith("Z")
    payload = body["result_payload"]
    assert payload["schema_version"] == 1
    assert payload["dicing_version"] == "0.5.0"
    assert payload["extras"] is None
    assert payload["result"]["total"] == 15


async def test_seed_makes_roll_reproducible(client: httpx.AsyncClient) -> None:
    first = (await _roll(client, {"notation": "4d6kh3+2", "seed": 42})).json()
    second = (await _roll(client, {"notation": "4d6kh3+2", "seed": 42})).json()

    assert first["result_payload"] == second["result_payload"]


async def test_seed_is_generated_when_omitted(client: httpx.AsyncClient) -> None:
    body = (await _roll(client, {"notation": "1d20"})).json()

    assert isinstance(body["seed"], int)
    assert 0 <= body["seed"] <= 2**63 - 1


@pytest.mark.parametrize(
    ("notation", "slug", "extensions"),
    [
        ("4d6xx", "dice-notation-invalid", {"position": 4}),
        ("2d6kh9", "dice-expression-invalid", {}),
        ("1d0", "dice-expression-invalid", {}),
        ("101d6", "dice-limit-exceeded", {"limit": 100, "actual": 101}),
        ("100d6+100d6+1d6", "dice-limit-exceeded", {"limit": 200, "actual": 201}),
        ("1d1001", "dice-limit-exceeded", {"limit": 1000, "actual": 1001}),
        ("+".join(["1d6"] * 21), "dice-limit-exceeded", {"limit": 20, "actual": 21}),
        ("1d6+1000001", "dice-limit-exceeded", {"limit": 1_000_000, "actual": 1_000_001}),
    ],
)
async def test_dicing_errors_are_mapped(
    client: httpx.AsyncClient,
    notation: str,
    slug: str,
    extensions: dict[str, int],
) -> None:
    response = await _roll(client, {"notation": notation})

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["type"] == f"urn:dice:error:{slug}"
    assert body["status"] == 422
    for key, value in extensions.items():
        assert body[key] == value


async def test_notation_length_limit_is_checked_before_parsing(client: httpx.AsyncClient) -> None:
    response = await _roll(client, {"notation": "1d6" * 43})

    assert response.status_code == 422
    body = response.json()
    assert body["type"] == "urn:dice:error:dice-limit-exceeded"
    assert body["limit"] == 128
    assert body["actual"] == 129


async def test_literal_length_limit_is_checked_before_parsing(client: httpx.AsyncClient) -> None:
    response = await _roll(client, {"notation": "1234567890d6"})

    assert response.status_code == 422
    body = response.json()
    assert body["type"] == "urn:dice:error:dice-limit-exceeded"
    assert body["limit"] == 9
    assert body["actual"] == 10


async def test_seed_out_of_range_is_validation_failure(client: httpx.AsyncClient) -> None:
    response = await _roll(client, {"notation": "1d6", "seed": 2**63})

    assert response.status_code == 422
    body = response.json()
    assert body["type"] == "urn:dice:error:validation-failed"
    assert body["errors"][0]["loc"] == ["body", "seed"]


async def test_malformed_json(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/rolls",
        content=b"{",
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 400
    assert response.json()["type"] == "urn:dice:error:malformed-request"


async def test_invalid_utf8_body(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/rolls",
        content=b"\xff\xfe",
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 400
    assert response.json()["type"] == "urn:dice:error:malformed-request"


async def test_request_id_is_echoed(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/rolls",
        json={"notation": "4d6xx"},
        headers={"X-Request-Id": "client-request-id"},
    )

    assert response.headers["X-Request-Id"] == "client-request-id"
    assert response.json()["request_id"] == "client-request-id"


async def test_method_not_allowed(client: httpx.AsyncClient) -> None:
    response = await client.put("/api/v1/rolls")

    assert response.status_code == 405
    assert response.json()["type"] == "urn:dice:error:method-not-allowed"
    assert "Allow" in response.headers
