from typing import cast

import httpx
import pytest
from dishka import AsyncContainer, Provider, Scope, provide
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from dice_api.auth.models import User
from dice_api.auth.ports import PasswordHasher
from dice_api.config import Settings
from dice_api.main import create_app

pytestmark = pytest.mark.integration


class FakeHasher:
    def hash(self, password: str) -> str:
        return f"fake:{password}"

    def verify(self, password: str, password_hash: str) -> bool:
        return password_hash == f"fake:{password}"


class FakeHasherProvider(Provider):
    scope = Scope.APP

    @provide
    def hasher(self) -> PasswordHasher:
        return FakeHasher()


async def test_route_uses_password_port_from_di(settings: Settings) -> None:
    app = create_app(settings, providers=(FakeHasherProvider(),))
    container = cast("AsyncContainer", app.state.dishka_container)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/v1/auth/register",
                json={"email": "di@example.com", "password": "password123"},
            )
            assert response.status_code == 201

            factory = await container.get(async_sessionmaker[AsyncSession])
            async with factory() as session:
                user = await session.scalar(select(User).where(User.email == "di@example.com"))
                assert user is not None
                assert user.password_hash == "fake:password123"

            login = await client.post(
                "/api/v1/auth/login",
                json={"email": "di@example.com", "password": "password123"},
            )
            assert login.status_code == 200

            engine = await container.get(AsyncEngine)
            async with engine.begin() as connection:
                await connection.execute(text("TRUNCATE TABLE refresh_tokens, users CASCADE"))
    finally:
        await container.close()
