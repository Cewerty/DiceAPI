import httpx
import pytest


@pytest.fixture
def boom(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_unexpected(*_args: object) -> None:
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr("dice_api.rolls.api.roll_notation", raise_unexpected)


async def test_unexpected_error_is_a_safe_problem(client: httpx.AsyncClient, boom: None) -> None:
    response = await client.post("/api/v1/rolls", json={"notation": "1d6"})

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["type"] == "urn:dice:error:internal-error"
    assert "secret" not in body["detail"]
    assert "Traceback" not in response.text
    assert body["request_id"] == response.headers["X-Request-Id"]
