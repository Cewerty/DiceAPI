from collections.abc import AsyncIterator

import httpx
import pytest

from dice_api.config import Settings
from dice_api.main import create_app


@pytest.fixture
def settings() -> Settings:
    return Settings(
        app_env="test",
        log_format="text",
        redis_url="mem://",
        rate_limit_anon_per_min=1000,
        rate_limit_user_per_min=1000,
        rate_limit_read_per_min=1000,
    )


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client
