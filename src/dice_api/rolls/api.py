from __future__ import annotations

from contextlib import suppress
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Literal, cast
from uuid import UUID

import structlog
from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Query, Request, Response

from dice_api.audit.cursor import HistoryFilters, decode_cursor
from dice_api.audit.repository import list_rolls
from dice_api.auth.deps import CurrentUser, OptionalUser
from dice_api.prefabs import service as prefabs_service
from dice_api.rolls import repository
from dice_api.rolls.models import Roll
from dice_api.rolls.repository import RollRecord
from dice_api.rolls.schemas import ResultPayload, RollListResponse, RollRequest, RollResponse, now_utc
from dice_api.rolls.service import PerformedRoll, roll_notation
from dice_api.shared.di import RandomStrategyFactoryDep, SessionDep, SettingsDep
from dice_api.shared.errors import AppError, problem_responses
from dice_api.shared.redis import cache_get, cache_set, enforce_read_rate_limit, enforce_roll_rate_limit

if TYPE_CHECKING:
    from dice_api.config import Settings

logger = structlog.get_logger()

router = APIRouter(
    prefix="/api/v1",
    tags=["rolls"],
    responses=problem_responses(400, 401, 404, 409, 422, 429, 500, 503),
)

_MAX_KEY_LENGTH = 255
_RETRY_AFTER = {"Retry-After": "1"}


def _result_payload(roll: PerformedRoll) -> ResultPayload:
    return ResultPayload.model_validate(roll.payload())


def _anonymous_response(roll: PerformedRoll) -> RollResponse:
    return RollResponse(
        id=None,
        source=roll.source,
        notation=roll.notation,
        resolved_expression=roll.resolved_expression,
        prefab_slug=roll.prefab_slug,
        params=roll.params,
        seed=roll.seed,
        result_payload=_result_payload(roll),
        created_at=now_utc(),
    )


async def _perform(
    body: RollRequest,
    user_id: UUID | None,
    session: SessionDep,
    settings: Settings,
    random: RandomStrategyFactoryDep,
) -> tuple[PerformedRoll, int | None]:
    if body.prefab is not None:
        definition = await prefabs_service.get(session, body.prefab, user_id)
        return prefabs_service.roll(definition, body.params, body.seed, settings, random), definition.revision
    return roll_notation(cast("str", body.notation), body.seed, settings, random), None


def _response_from_row(row: Roll) -> RollResponse:
    return RollResponse(
        id=row.id,
        source=cast("Literal['notation', 'prefab']", row.source),
        notation=row.notation,
        resolved_expression=row.resolved_expression,
        prefab_slug=row.prefab_slug,
        params=row.params,
        seed=row.seed,
        result_payload=ResultPayload.model_validate(row.result_payload),
        created_at=row.created_at,
    )


@router.post("/rolls", response_model=RollResponse, responses={201: {"model": RollResponse}})
@inject
async def create_roll(
    body: RollRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    random: RandomStrategyFactoryDep,
    user: OptionalUser,
) -> RollResponse:
    await enforce_roll_rate_limit(request, user, settings)

    if user is None:
        cache_key = f"roll:anon:{repository.hash_request(body)}" if body.seed is not None else None
        if cache_key is not None:
            cached = await cache_get(cache_key)
            if cached is not None:
                return RollResponse.model_validate(cached)
        performed, _revision = await _perform(body, None, session, settings, random)
        result = _anonymous_response(performed)
        if cache_key is not None:
            await cache_set(cache_key, result.model_dump(mode="json"), settings.anon_roll_cache_ttl)
        return result

    key = request.headers.get("Idempotency-Key")
    if key is None or len(key) == 0 or len(key) > _MAX_KEY_LENGTH:
        raise AppError("invalid-idempotency-key")

    user_id = user.id
    reservation = await repository.reserve_key(
        session,
        user_id,
        key,
        repository.hash_request(body),
        settings.idempotency_inflight_ttl,
    )
    if reservation.status == "mismatch":
        logger.warning("idempotency_conflict", reason="payload_mismatch")
        raise AppError("idempotency-payload-mismatch")
    if reservation.status == "in_progress":
        logger.warning("idempotency_conflict", reason="in_progress")
        raise AppError("idempotency-in-progress", headers=_RETRY_AFTER)
    if reservation.status == "replay":
        logger.info("idempotency_replayed")
        response.status_code = 200
        response.headers["Idempotency-Replayed"] = "true"
        return RollResponse.model_validate(cast("dict[str, object]", reservation.response))

    try:
        performed, prefab_revision = await _perform(body, user_id, session, settings, random)
        record = RollRecord(
            source=performed.source,
            notation=performed.notation,
            resolved_expression=performed.resolved_expression,
            prefab_slug=performed.prefab_slug,
            prefab_revision=prefab_revision,
            params=performed.params,
            seed=performed.seed,
            result_payload=performed.payload(),
            created_at=now_utc(),
        )
        row = await repository.insert_roll(session, user_id, record)
        result = _response_from_row(row)
        await repository.complete_key(session, user_id, key, row.id, result.model_dump(mode="json"))
    except Exception:
        await session.rollback()
        with suppress(Exception):
            await repository.release_key(session, user_id, key)
        raise

    response.status_code = 201
    response.headers["Location"] = f"/api/v1/rolls/{result.id}"
    return result


@router.get("/rolls", response_model=RollListResponse)
@inject
async def history(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sort: Literal["-created_at", "created_at"] = "-created_at",
    source: Literal["notation", "prefab"] | None = None,
    prefab_slug: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    cursor: str | None = None,
) -> RollListResponse:
    await enforce_read_rate_limit(request, user, settings)
    filters = HistoryFilters(
        source=source,
        prefab_slug=prefab_slug,
        created_from=_as_utc(created_from),
        created_to=_as_utc(created_to),
        sort=sort,
    )
    cursor_id = decode_cursor(cursor, filters) if cursor is not None else None
    rows, next_cursor = await list_rolls(session, user.id, filters, cursor_id, limit)
    return RollListResponse(items=[_response_from_row(row) for row in rows], next_cursor=next_cursor)


@router.get("/rolls/{roll_id}", response_model=RollResponse)
@inject
async def read_roll(
    roll_id: int,
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> RollResponse:
    await enforce_read_rate_limit(request, user, settings)
    cache_key = f"roll:{user.id}:{roll_id}"
    cached = await cache_get(cache_key)
    if cached is not None:
        return RollResponse.model_validate(cached)
    row = await repository.get_roll(session, user.id, roll_id)
    if row is None:
        raise AppError("not-found")
    result = _response_from_row(row)
    await cache_set(cache_key, result.model_dump(mode="json"), settings.roll_cache_ttl)
    return result


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
