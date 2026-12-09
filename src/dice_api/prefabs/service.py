from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from sqlalchemy import select

from dice_api.prefabs.models import CustomPrefab
from dice_api.prefabs.registry import SYSTEM_PREFABS, SystemPrefab
from dice_api.prefabs.templates import ParamSpec, render, resolve_params, validate_template
from dice_api.rolls.service import PerformedRoll, roll_expression
from dice_api.shared.errors import AppError

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from dice_api.config import Settings
    from dice_api.prefabs.schemas import CustomParamSpec, PrefabCreate, PrefabUpdate
    from dice_api.rolls.ports import RandomStrategyFactory


@dataclass(frozen=True, slots=True)
class PrefabDefinition:
    kind: Literal["system", "custom"]
    system: str
    name: str
    description: str
    params_schema: dict[str, Any] | list[dict[str, Any]]
    revision: int
    slug: str | None = None
    id: UUID | None = None
    template: str | None = None
    params: list[ParamSpec] | None = None


def _system_definition(prefab: SystemPrefab) -> PrefabDefinition:
    return PrefabDefinition(
        kind="system",
        slug=prefab.slug,
        id=None,
        system=prefab.system,
        name=prefab.name,
        description=prefab.description,
        params_schema=prefab.params_schema,
        revision=1,
    )


def custom_definition(row: CustomPrefab) -> PrefabDefinition:
    return PrefabDefinition(
        kind="custom",
        slug=None,
        id=row.id,
        system=row.system,
        name=row.name,
        description=row.description,
        params_schema=row.params_schema,
        revision=row.revision,
        template=row.template,
        params=[
            ParamSpec(
                name=item["name"],
                min=item["min"],
                max=item["max"],
                default=item["default"],
            )
            for item in row.params_schema
        ],
    )


def list_system(system: str | None = None) -> list[PrefabDefinition]:
    return [
        _system_definition(prefab) for prefab in SYSTEM_PREFABS.values() if system is None or prefab.system == system
    ]


async def list_custom(session: AsyncSession, user_id: UUID, system: str | None = None) -> list[PrefabDefinition]:
    statement = select(CustomPrefab).where(CustomPrefab.user_id == user_id)
    if system is not None:
        statement = statement.where(CustomPrefab.system == system)
    rows = list(await session.scalars(statement.order_by(CustomPrefab.created_at)))
    return [custom_definition(row) for row in rows]


async def get(session: AsyncSession, identifier: str, user_id: UUID | None) -> PrefabDefinition:
    try:
        prefab_id = UUID(identifier)
    except ValueError:
        prefab_id = None
    if prefab_id is not None:
        if user_id is None:
            raise AppError("not-found")
        row = await session.get(CustomPrefab, prefab_id)
        if row is None or row.user_id != user_id:
            raise AppError("not-found")
        return custom_definition(row)
    prefab = SYSTEM_PREFABS.get(identifier)
    if prefab is None:
        raise AppError("not-found")
    return _system_definition(prefab)


def _specs(params: list[CustomParamSpec]) -> list[ParamSpec]:
    return [ParamSpec(name=item.name, min=item.min, max=item.max, default=item.default) for item in params]


async def create_custom(
    session: AsyncSession,
    user_id: UUID,
    body: PrefabCreate,
    settings: Settings,
    random: RandomStrategyFactory,
) -> CustomPrefab:
    specs = _specs(body.params)
    validate_template(body.template, specs, settings, random)
    row = CustomPrefab(
        user_id=user_id,
        system=body.system,
        name=body.name,
        description=body.description,
        template=body.template,
        params_schema=[item.model_dump() for item in body.params],
        revision=1,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def update_custom(
    session: AsyncSession,
    user_id: UUID,
    prefab_id: UUID,
    body: PrefabUpdate,
    settings: Settings,
    random: RandomStrategyFactory,
) -> CustomPrefab:
    row = await session.get(CustomPrefab, prefab_id)
    if row is None or row.user_id != user_id:
        raise AppError("not-found")
    template = body.template if body.template is not None else row.template
    specs = _specs(body.params) if body.params is not None else custom_definition(row).params or []
    validate_template(template, specs, settings, random)
    if body.name is not None:
        row.name = body.name
    if body.description is not None:
        row.description = body.description
    if body.system is not None:
        row.system = body.system
    row.template = template
    if body.params is not None:
        row.params_schema = [item.model_dump() for item in body.params]
    row.revision += 1
    await session.commit()
    await session.refresh(row)
    return row


async def delete_custom(session: AsyncSession, user_id: UUID, prefab_id: UUID) -> None:
    row = await session.get(CustomPrefab, prefab_id)
    if row is None or row.user_id != user_id:
        raise AppError("not-found")
    await session.delete(row)
    await session.commit()


def roll(
    definition: PrefabDefinition,
    params: dict[str, int | str],
    seed: int | None,
    settings: Settings,
    random: RandomStrategyFactory,
) -> PerformedRoll:
    if definition.kind == "system":
        prefab = SYSTEM_PREFABS[definition.slug or ""]
        return prefab.build(params, seed, settings, random)
    if definition.template is None or definition.id is None:
        raise AppError("not-found")
    values = resolve_params(definition.params or [], params)
    expression = render(definition.template, values)
    return roll_expression(
        expression,
        seed,
        settings,
        random,
        prefab_slug=str(definition.id),
        params=values,
    )
