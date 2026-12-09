"""Append-only roll writes and idempotency reservation."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from dice_api.rolls.models import IdempotencyKey, Roll

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from dice_api.rolls.schemas import RollRequest


@dataclass(frozen=True, slots=True)
class RollRecord:
    source: str
    notation: str | None
    resolved_expression: str
    prefab_slug: str | None
    prefab_revision: int | None
    params: dict[str, int | str]
    seed: int
    result_payload: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Reservation:
    status: Literal["reserved", "replay", "mismatch", "in_progress"]
    response: dict[str, Any] | None = None


def hash_request(body: RollRequest) -> str:
    canonical = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


async def reserve_key(
    session: AsyncSession,
    user_id: UUID,
    key: str,
    request_hash: str,
    inflight_ttl: int,
) -> Reservation:
    for _ in range(2):
        session.add(IdempotencyKey(user_id=user_id, key=key, request_hash=request_hash))
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            existing = await session.get(IdempotencyKey, (user_id, key))
            if existing is None:
                continue
            if existing.request_hash != request_hash:
                return Reservation("mismatch")
            if existing.response is not None:
                return Reservation("replay", existing.response)
            if existing.created_at <= datetime.now(UTC) - timedelta(seconds=inflight_ttl):
                await session.delete(existing)
                await session.commit()
                continue
            return Reservation("in_progress")
        return Reservation("reserved")
    return Reservation("in_progress")


async def release_key(session: AsyncSession, user_id: UUID, key: str) -> None:
    await session.execute(
        delete(IdempotencyKey).where(
            IdempotencyKey.user_id == user_id,
            IdempotencyKey.key == key,
            IdempotencyKey.response.is_(None),
        ),
    )
    await session.commit()


async def insert_roll(session: AsyncSession, user_id: UUID, record: RollRecord) -> Roll:
    roll = Roll(
        user_id=user_id,
        source=record.source,
        notation=record.notation,
        resolved_expression=record.resolved_expression,
        prefab_slug=record.prefab_slug,
        prefab_revision=record.prefab_revision,
        params=record.params,
        seed=record.seed,
        result_payload=record.result_payload,
        created_at=record.created_at,
    )
    session.add(roll)
    await session.flush()
    return roll


async def complete_key(
    session: AsyncSession,
    user_id: UUID,
    key: str,
    roll_id: int,
    response: dict[str, Any],
) -> None:
    idempotency = await session.get(IdempotencyKey, (user_id, key))
    if idempotency is None:
        raise RuntimeError("idempotency reservation disappeared")
    idempotency.roll_id = roll_id
    idempotency.response = response
    await session.commit()


async def get_roll(session: AsyncSession, user_id: UUID, roll_id: int) -> Roll | None:
    roll = await session.get(Roll, roll_id)
    if roll is None or roll.user_id != user_id:
        return None
    return roll
