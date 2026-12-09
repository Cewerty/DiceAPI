"""System prefab registry: typed code, versioned with the API release."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from dicing import create_dice, create_dicepool

from dice_api.prefabs.templates import validation_error
from dice_api.rolls.service import PerformedRoll, resolve_seed, roll_expression, roll_pool

if TYPE_CHECKING:
    from collections.abc import Callable

    from dice_api.config import Settings
    from dice_api.rolls.ports import RandomStrategyFactory

SystemName = Literal["dnd", "wod", "fate", "generic"]
Params = dict[str, int | str]


@dataclass(frozen=True, slots=True)
class SystemPrefab:
    slug: str
    system: SystemName
    name: str
    description: str
    params_schema: dict[str, Any]
    build: Callable[[Params, int | None, Settings, RandomStrategyFactory], PerformedRoll]


def _unknown_param(name: str) -> None:
    raise validation_error(["params", name], "Unknown parameter.")


def _int_param(
    params: Params, name: str, *, default: int | None = None, low: int | None = None, high: int | None = None
) -> int:
    value = params.get(name, default)
    if value is None:
        raise validation_error(["params", name], "Field required.")
    if isinstance(value, bool) or not isinstance(value, int):
        raise validation_error(["params", name], "Input should be a valid integer.")
    if (low is not None and value < low) or (high is not None and value > high):
        raise validation_error(["params", name], f"Value must be between {low} and {high}.")
    return value


def _reject_unknown(params: Params, allowed: set[str]) -> None:
    unknown = set(params) - allowed
    if unknown:
        _unknown_param(min(unknown))


def _ability_score(
    params: Params,
    seed: int | None,
    settings: Settings,
    random: RandomStrategyFactory,
) -> PerformedRoll:
    _reject_unknown(params, set())
    return roll_expression("4d6kh3", seed, settings, random, prefab_slug="dnd.ability-score", params={})


def _attack(
    params: Params,
    seed: int | None,
    settings: Settings,
    random: RandomStrategyFactory,
) -> PerformedRoll:
    _reject_unknown(params, {"advantage", "modifier"})
    advantage = params.get("advantage", "none")
    if advantage not in ("none", "adv", "dis"):
        raise validation_error(["params", "advantage"], "Value must be one of: none, adv, dis.")
    modifier = _int_param(params, "modifier", default=0)
    base = {"none": "1d20", "adv": "2d20kh1", "dis": "2d20kl1"}[advantage]
    suffix = f"+{modifier}" if modifier > 0 else (str(modifier) if modifier < 0 else "")
    return roll_expression(
        f"{base}{suffix}",
        seed,
        settings,
        random,
        prefab_slug="dnd.attack",
        params={"advantage": advantage, "modifier": modifier},
    )


def _wod_pool(
    params: Params,
    seed: int | None,
    _settings: Settings,
    random: RandomStrategyFactory,
) -> PerformedRoll:
    _reject_unknown(params, {"dice", "difficulty"})
    dice_count = _int_param(params, "dice", low=1, high=50)
    difficulty = _int_param(params, "difficulty", default=6, low=2, high=10)
    actual_seed = resolve_seed(seed)
    pool = create_dicepool(
        [create_dice(1, 10, random_strategy=random.create(f"{actual_seed}:{index}")) for index in range(dice_count)],
    )
    rolls = pool.roll_each()
    successes = sum(1 for roll in rolls if roll >= difficulty)
    ones = sum(1 for roll in rolls if roll == 1)
    extras = {"successes": successes, "ones": ones, "botch": successes == 0 and ones > 0}
    return roll_pool(
        f"{dice_count}d10",
        rolls,
        successes,
        actual_seed,
        prefab_slug="wod.pool",
        params={"dice": dice_count, "difficulty": difficulty},
        extras=extras,
    )


def _fate(
    params: Params,
    seed: int | None,
    _settings: Settings,
    random: RandomStrategyFactory,
) -> PerformedRoll:
    _reject_unknown(params, {"modifier"})
    modifier = _int_param(params, "modifier", default=0)
    actual_seed = resolve_seed(seed)
    pool = create_dicepool(
        [create_dice(-1, 1, random_strategy=random.create(f"{actual_seed}:{index}")) for index in range(4)],
    )
    faces = pool.roll_each()
    return roll_pool(
        "4dF",
        faces,
        sum(faces) + modifier,
        actual_seed,
        prefab_slug="fate.4df",
        params={"modifier": modifier},
        extras={"faces": faces},
    )


SYSTEM_PREFABS: dict[str, SystemPrefab] = {
    prefab.slug: prefab
    for prefab in (
        SystemPrefab(
            slug="dnd.ability-score",
            system="dnd",
            name="D&D ability score",
            description="Roll 4d6 and keep the highest 3.",
            params_schema={},
            build=_ability_score,
        ),
        SystemPrefab(
            slug="dnd.attack",
            system="dnd",
            name="D&D attack roll",
            description="d20 attack roll with advantage/disadvantage and a modifier.",
            params_schema={
                "advantage": {"type": "string", "enum": ["none", "adv", "dis"], "default": "none"},
                "modifier": {"type": "integer", "default": 0},
            },
            build=_attack,
        ),
        SystemPrefab(
            slug="wod.pool",
            system="wod",
            name="World of Darkness dice pool",
            description="Roll Nd10; result.total is the number of successes (>= difficulty).",
            params_schema={
                "dice": {"type": "integer", "minimum": 1, "maximum": 50},
                "difficulty": {"type": "integer", "minimum": 2, "maximum": 10, "default": 6},
            },
            build=_wod_pool,
        ),
        SystemPrefab(
            slug="fate.4df",
            system="fate",
            name="Fate 4dF",
            description="Roll four Fate dice (-1..1) and add a modifier.",
            params_schema={"modifier": {"type": "integer", "default": 0}},
            build=_fate,
        ),
    )
}
