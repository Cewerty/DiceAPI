import httpx
import pytest

pytestmark = pytest.mark.integration


async def _register(client: httpx.AsyncClient, email: str = "user@example.com") -> httpx.Response:
    return await client.post("/api/v1/auth/register", json={"email": email, "password": "password123"})


async def _login(client: httpx.AsyncClient, email: str = "user@example.com") -> dict[str, object]:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": "password123"})
    assert response.status_code == 200
    return response.json()  # ty: ignore[unsound-return]


async def test_register_normalizes_email_and_rejects_duplicates(client: httpx.AsyncClient) -> None:
    response = await _register(client, "User@Example.COM")

    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "user@example.com"
    assert body["id"]
    assert body["created_at"].endswith("Z")
    assert "." not in body["created_at"]

    duplicate = await _register(client, "user@example.com")
    assert duplicate.status_code == 409
    assert duplicate.json()["type"] == "urn:dice:error:email-already-exists"


async def test_short_password_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "user@example.com", "password": "short"},
    )

    assert response.status_code == 422
    assert response.json()["type"] == "urn:dice:error:validation-failed"


async def test_login_me_and_authentication_errors(client: httpx.AsyncClient) -> None:
    await _register(client)

    wrong = await client.post(
        "/api/v1/auth/login",
        json={"email": "user@example.com", "password": "wrong-password"},
    )
    assert wrong.status_code == 401
    assert wrong.json()["type"] == "urn:dice:error:invalid-credentials"

    tokens = await _login(client)
    me = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "user@example.com"

    missing = await client.get("/api/v1/users/me")
    assert missing.status_code == 401
    assert missing.json()["type"] == "urn:dice:error:authentication-required"
    assert missing.headers["WWW-Authenticate"] == "Bearer"

    as_refresh = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {tokens['refresh_token']}"},
    )
    assert as_refresh.status_code == 401


async def test_refresh_rotation_and_reuse_detection(client: httpx.AsyncClient) -> None:
    await _register(client)
    tokens = await _login(client)

    refreshed = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    new_tokens = refreshed.json()
    assert new_tokens["refresh_token"] != tokens["refresh_token"]

    reused = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reused.status_code == 401
    assert reused.json()["type"] == "urn:dice:error:refresh-token-reused"

    revoked = await client.post("/api/v1/auth/refresh", json={"refresh_token": new_tokens["refresh_token"]})
    assert revoked.status_code == 401


async def test_logout_revokes_refresh_token(client: httpx.AsyncClient) -> None:
    await _register(client)
    tokens = await _login(client)

    logout = await client.post("/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert logout.status_code == 204

    after = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert after.status_code == 401
    assert after.json()["type"] == "urn:dice:error:refresh-token-reused"
