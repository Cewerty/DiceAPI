import asyncio
import time

import httpx
import pytest

pytestmark = pytest.mark.integration


async def test_parser_limits_smoke(client: httpx.AsyncClient) -> None:
    huge = [client.post("/api/v1/rolls", json={"notation": "1000000000d6"}) for _ in range(20)]
    long = [client.post("/api/v1/rolls", json={"notation": "1d6" * 43}) for _ in range(20)]

    started = time.perf_counter()
    responses = await asyncio.gather(*huge, *long)
    elapsed = time.perf_counter() - started

    assert all(response.status_code == 422 for response in responses)
    assert all(response.json()["type"] == "urn:dice:error:dice-limit-exceeded" for response in responses)
    assert elapsed < 10
    assert (await client.get("/health/live")).status_code == 200
