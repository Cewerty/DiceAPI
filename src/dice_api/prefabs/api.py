from __future__ import annotations

from typing import Literal, cast
from uuid import UUID

from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Request, Response

from dice_api.auth.deps import CurrentUser, OptionalUser
from dice_api.prefabs import service
from dice_api.prefabs.schemas import (
    PrefabCreate,
    PrefabListResponse,
    PrefabResponse,
    PrefabUpdate,
    SystemName,
)
from dice_api.shared.di import RandomStrategyFactoryDep, SessionDep, SettingsDep
from dice_api.shared.errors import problem_responses
from dice_api.shared.redis import enforce_prefab_write_rate_limit, enforce_read_rate_limit

router = APIRouter(
    prefix="/api/v1",
    tags=["prefabs"],
    responses=problem_responses(400, 401, 404, 409, 422, 429, 500, 503),
)


def _response(definition: service.PrefabDefinition) -> PrefabResponse:
    return PrefabResponse(
        kind=definition.kind,
        id=definition.id,
        slug=definition.slug,
        system=cast("SystemName", definition.system),
        name=definition.name,
        description=definition.description,
        params_schema=definition.params_schema,
        revision=definition.revision,
    )


@router.get("/prefabs", response_model=PrefabListResponse)
@inject
async def list_prefabs(
    request: Request,
    user: OptionalUser,
    session: SessionDep,
    settings: SettingsDep,
    system: SystemName | None = None,
    kind: Literal["system", "custom"] | None = None,
) -> PrefabListResponse:
    await enforce_read_rate_limit(request, user, settings)
    items: list[service.PrefabDefinition] = []
    if kind != "custom":
        items.extend(service.list_system(system))
    if kind != "system" and user is not None:
        items.extend(await service.list_custom(session, user.id, system))
    return PrefabListResponse(items=[_response(item) for item in items])


@router.get("/prefabs/{identifier}", response_model=PrefabResponse)
@inject
async def get_prefab(
    identifier: str,
    request: Request,
    user: OptionalUser,
    session: SessionDep,
    settings: SettingsDep,
) -> PrefabResponse:
    await enforce_read_rate_limit(request, user, settings)
    definition = await service.get(session, identifier, user.id if user is not None else None)
    return _response(definition)


@router.post("/prefabs", status_code=201, response_model=PrefabResponse)
@inject
async def create_prefab(
    body: PrefabCreate,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    random: RandomStrategyFactoryDep,
) -> PrefabResponse:
    await enforce_prefab_write_rate_limit(user, settings)
    row = await service.create_custom(session, user.id, body, settings, random)
    return _response(service.custom_definition(row))


@router.patch("/prefabs/{prefab_id}", response_model=PrefabResponse)
@inject
async def update_prefab(
    prefab_id: UUID,
    body: PrefabUpdate,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    random: RandomStrategyFactoryDep,
) -> PrefabResponse:
    await enforce_prefab_write_rate_limit(user, settings)
    row = await service.update_custom(session, user.id, prefab_id, body, settings, random)
    return _response(service.custom_definition(row))


@router.delete("/prefabs/{prefab_id}", status_code=204, response_model=None)
@inject
async def delete_prefab(
    prefab_id: UUID,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
) -> Response:
    await enforce_prefab_write_rate_limit(user, settings)
    await service.delete_custom(session, user.id, prefab_id)
    return Response(status_code=204)
