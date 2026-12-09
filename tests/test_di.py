from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
import pytest
from dishka import AsyncContainer, Provider, Scope, provide

from dice_api.auth.ports import PasswordHasher, TokenPair, TokenService
from dice_api.config import Settings
from dice_api.main import create_app
from dice_api.rolls.ports import RandomStrategyFactory
from dice_api.rolls.service import roll_notation
from dice_api.shared.di import create_container


class FakeHasher:
    def hash(self, password: str) -> str:
        return f"fake:{password}"

    def verify(self, password: str, password_hash: str) -> bool:
        return password_hash == f"fake:{password}"


class FakeTokens:
    def create_pair(self, user_id: UUID) -> TokenPair:
        return TokenPair("access", "refresh", 1800, uuid4(), datetime.now(UTC))

    def decode_access(self, token: str) -> UUID:
        return UUID(int=0)

    def decode_refresh(self, token: str) -> tuple[UUID, UUID]:
        return UUID(int=0), UUID(int=0)


class FakeRandom:
    def randint(self, smallest: int, biggest: int) -> int:
        return biggest


class FakeRandomFactory:
    def create(self, seed: int | str) -> FakeRandom:
        return FakeRandom()


class FakeProvider(Provider):
    scope = Scope.APP

    @provide
    def hasher(self) -> PasswordHasher:
        return FakeHasher()

    @provide
    def tokens(self) -> TokenService:
        return FakeTokens()

    @provide
    def random_factory(self) -> RandomStrategyFactory:
        return FakeRandomFactory()


@pytest.fixture
async def container() -> AsyncIterator[AsyncContainer]:
    instance = create_container(Settings(app_env="test"), (FakeProvider(),))
    yield instance
    await instance.close()


async def test_ports_are_resolved_from_di(container: AsyncContainer) -> None:
    hasher = await container.get(PasswordHasher)
    tokens = await container.get(TokenService)
    random_factory = await container.get(RandomStrategyFactory)

    assert isinstance(hasher, FakeHasher)
    assert isinstance(tokens, FakeTokens)
    assert isinstance(random_factory, FakeRandomFactory)
    assert hasher.verify("secret", hasher.hash("secret"))


async def test_rng_is_swappable_through_di(container: AsyncContainer) -> None:
    random_factory = await container.get(RandomStrategyFactory)

    roll = roll_notation("1d6", 1, Settings(app_env="test"), random_factory)

    assert roll.result["total"] == 6


async def test_route_uses_rng_port() -> None:
    app = create_app(Settings(app_env="test"), providers=(FakeProvider(),))
    container = app.state.dishka_container
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post("/api/v1/rolls", json={"notation": "1d6", "seed": 1})
    finally:
        await container.close()

    assert response.status_code == 200
    assert response.json()["result_payload"]["result"]["total"] == 6


async def test_real_adapters_are_the_default() -> None:
    default = create_container(Settings(app_env="test"))
    try:
        hasher = await default.get(PasswordHasher)
        tokens = await default.get(TokenService)
        random_factory = await default.get(RandomStrategyFactory)
    finally:
        await default.close()

    assert type(hasher).__name__ == "Argon2PasswordHasher"
    assert type(tokens).__name__ == "JoserfcTokenService"
    assert type(random_factory).__name__ == "DicingRandomStrategyFactory"
