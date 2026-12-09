"""Redis-backed cache and fixed-window rate limiting (cashews), fail-open by design."""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any

import structlog
from cashews import cache

from dice_api.shared.errors import AppError

if TYPE_CHECKING:
    from fastapi import Request

    from dice_api.auth.models import User
    from dice_api.config import Settings

logger = structlog.get_logger()


def setup_cache(url: str) -> None:
    cache.setup(url)


async def close_cache() -> None:
    await cache.close()


async def clear_cache() -> None:
    await cache.clear()


def _unavailable(exc: Exception) -> None:
    logger.warning("redis_unavailable", error=type(exc).__name__)


async def cache_get(key: str) -> Any:
    try:
        return await cache.get(key)
    except Exception as exc:
        _unavailable(exc)
        return None


async def cache_set(key: str, value: Any, ttl: int) -> None:
    try:
        await cache.set(key, value, expire=ttl)
    except Exception as exc:
        _unavailable(exc)


async def redis_ready(timeout_seconds: float = 0.5) -> bool:
    try:
        async with asyncio.timeout(timeout_seconds):
            await cache.ping()
    except Exception as exc:
        _unavailable(exc)
        return False
    return True


def _client_ip(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"


async def _hit(bucket: str, identity: str, limit: int, period: int = 60) -> None:
    key = f"rate:{bucket}:{identity}:{int(time.time() // period)}"
    try:
        count = await cache.incr(key, expire=period)
    except Exception as exc:
        _unavailable(exc)
        return
    if not isinstance(count, int):
        return
    if count > limit:
        retry_after = max(1, period - int(time.time() % period))
        logger.warning("rate_limited", bucket=bucket)
        raise AppError("rate-limit-exceeded", headers={"Retry-After": str(retry_after)})


async def enforce_roll_rate_limit(request: Request, user: User | None, settings: Settings) -> None:
    if user is None:
        await _hit("rolls_anon", _client_ip(request), settings.rate_limit_anon_per_min)
    else:
        await _hit("rolls_user", str(user.id), settings.rate_limit_user_per_min)


async def enforce_read_rate_limit(request: Request, user: User | None, settings: Settings) -> None:
    identity = str(user.id) if user is not None else _client_ip(request)
    await _hit("read", identity, settings.rate_limit_read_per_min)


async def enforce_auth_rate_limit(request: Request, settings: Settings) -> None:
    await _hit("auth", _client_ip(request), settings.rate_limit_auth_per_min)


async def enforce_prefab_write_rate_limit(user: User, settings: Settings) -> None:
    await _hit("prefabs_write", str(user.id), settings.rate_limit_prefab_write_per_min)
