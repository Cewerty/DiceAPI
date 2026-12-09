from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, delete, or_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from dice_api.rolls.models import IdempotencyKey


async def cleanup_idempotency_keys(
    session_factory: async_sessionmaker[AsyncSession],
    ttl_seconds: int,
    inflight_ttl_seconds: int,
    interval_seconds: int = 3600,
) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        now = datetime.now(UTC)
        async with session_factory() as session:
            await session.execute(
                delete(IdempotencyKey).where(
                    or_(
                        and_(
                            IdempotencyKey.response.is_(None),
                            IdempotencyKey.created_at < now - timedelta(seconds=inflight_ttl_seconds),
                        ),
                        and_(
                            IdempotencyKey.response.is_not(None),
                            IdempotencyKey.created_at < now - timedelta(seconds=ttl_seconds),
                        ),
                    ),
                ),
            )
            await session.commit()
