"""Read-side queries for roll history."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select

from dice_api.audit.cursor import encode_cursor
from dice_api.rolls.models import Roll

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from dice_api.audit.cursor import HistoryFilters


async def list_rolls(
    session: AsyncSession,
    user_id: UUID,
    filters: HistoryFilters,
    cursor_id: int | None,
    limit: int,
) -> tuple[list[Roll], str | None]:
    statement = select(Roll).where(Roll.user_id == user_id)
    if filters.source is not None:
        statement = statement.where(Roll.source == filters.source)
    if filters.prefab_slug is not None:
        statement = statement.where(Roll.prefab_slug == filters.prefab_slug)
    if filters.created_from is not None:
        statement = statement.where(Roll.created_at >= filters.created_from)
    if filters.created_to is not None:
        statement = statement.where(Roll.created_at <= filters.created_to)

    descending = filters.sort == "-created_at"
    if cursor_id is not None:
        statement = statement.where(Roll.id < cursor_id if descending else Roll.id > cursor_id)
    statement = statement.order_by(Roll.id.desc() if descending else Roll.id.asc()).limit(limit + 1)

    rows = list(await session.scalars(statement))
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = encode_cursor(items[-1].id, filters) if has_more and items else None
    return items, next_cursor
