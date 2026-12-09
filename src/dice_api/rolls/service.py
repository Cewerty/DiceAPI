"""Dicing adapter: the only place where the library is called for expression rolls."""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from importlib.metadata import version
from typing import TYPE_CHECKING, Any, Literal

import structlog
from dicing import (
    DiceInvalidAmountError,
    DiceInvalidSidesError,
    DiceLimitError,
    NegativeThrowCountError,
    ParsedRoll,
    parse_dice_notation,
)
from lark.exceptions import LarkError

from dice_api.shared.errors import AppError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from dice_api.config import Settings
    from dice_api.rolls.ports import RandomStrategyFactory

logger = structlog.get_logger()

DICING_VERSION = version("dicing")

_LITERAL = re.compile(r"\d+")
_LIMIT_MESSAGE = re.compile(r"^(?P<name>\w+) exceeded: (?P<actual>\d+) > (?P<limit>\d+)$")
_LIMIT_LABELS = {
    "max_dice_per_group": "Dice per group",
    "max_total_dice": "Total dice",
    "max_sides": "Dice sides",
    "max_groups": "Dice groups",
    "max_modifier_abs": "Modifier",
}


@dataclass(frozen=True, slots=True)
class PerformedRoll:
    source: Literal["notation", "prefab"]
    notation: str | None
    resolved_expression: str
    prefab_slug: str | None
    params: dict[str, int | str]
    seed: int
    result: dict[str, Any]
    extras: dict[str, Any] | None = None

    @property
    def dice_count(self) -> int:
        return sum(len(group["rolls"]) for group in self.result["groups"])

    def payload(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "dicing_version": DICING_VERSION,
            "result": self.result,
            "extras": self.extras,
        }


def _limit_exceeded(limit: int, actual: int, label: str = "Dice") -> AppError:
    return AppError(
        "dice-limit-exceeded",
        detail=f"{label} limit exceeded.",
        extensions={"limit": limit, "actual": actual},
    )


def check_limits(expression: str, settings: Settings) -> None:
    if len(expression) > settings.dice_max_notation_length:
        raise _limit_exceeded(settings.dice_max_notation_length, len(expression), "Notation length")
    for literal in _LITERAL.findall(expression):
        if len(literal) > settings.dice_max_literal_digits:
            raise _limit_exceeded(settings.dice_max_literal_digits, len(literal), "Numeric literal length")


def _translate_limit_error(exc: DiceLimitError) -> AppError:
    match = _LIMIT_MESSAGE.match(str(exc))
    if match is None:
        return AppError("dice-limit-exceeded")
    label = _LIMIT_LABELS.get(match["name"], "Dice")
    return _limit_exceeded(int(match["limit"]), int(match["actual"]), label)


def _parse(expression: str, settings: Settings, random: RandomStrategyFactory, seed: int = 0) -> ParsedRoll:
    check_limits(expression, settings)
    try:
        return parse_dice_notation(
            expression,
            random_strategy=random.create(seed),
            max_dice_per_group=settings.dice_max_dice_per_group,
            max_total_dice=settings.dice_max_total_dice,
            max_sides=settings.dice_max_sides,
            max_groups=settings.dice_max_groups,
            max_modifier_abs=settings.dice_max_modifier_abs,
        )
    except DiceLimitError as exc:
        raise _translate_limit_error(exc) from exc
    except LarkError as exc:
        position = getattr(exc, "column", None)
        extensions = {"position": position} if position is not None else None
        raise AppError("dice-notation-invalid", extensions=extensions) from exc
    except (DiceInvalidAmountError, DiceInvalidSidesError, NegativeThrowCountError, ValueError) as exc:
        raise AppError("dice-expression-invalid") from exc


def validate_expression(expression: str, settings: Settings, random: RandomStrategyFactory) -> None:
    _parse(expression, settings, random)


def _execute(
    expression: str,
    seed: int,
    settings: Settings,
    random: RandomStrategyFactory,
) -> dict[str, Any]:
    parsed = _parse(expression, settings, random, seed)
    try:
        return parsed.roll_detailed().to_dict()
    except (DiceInvalidAmountError, DiceInvalidSidesError, NegativeThrowCountError, ValueError) as exc:
        raise AppError("dice-expression-invalid") from exc


def resolve_seed(seed: int | None) -> int:
    return seed if seed is not None else secrets.randbits(63)


def _log_executed(source: str, prefab_slug: str | None, expression: str, dice_count: int) -> None:
    logger.info(
        "roll_executed",
        source=source,
        prefab_slug=prefab_slug,
        notation_length=len(expression),
        dice_count=dice_count,
    )


def roll_notation(
    notation: str,
    seed: int | None,
    settings: Settings,
    random: RandomStrategyFactory,
) -> PerformedRoll:
    actual_seed = resolve_seed(seed)
    result = _execute(notation, actual_seed, settings, random)
    roll = PerformedRoll(
        source="notation",
        notation=notation,
        resolved_expression=notation,
        prefab_slug=None,
        params={},
        seed=actual_seed,
        result=result,
    )
    _log_executed("notation", None, notation, roll.dice_count)
    return roll


def roll_expression(
    expression: str,
    seed: int | None,
    settings: Settings,
    random: RandomStrategyFactory,
    *,
    prefab_slug: str,
    params: Mapping[str, int | str],
    extras: dict[str, Any] | None = None,
) -> PerformedRoll:
    actual_seed = resolve_seed(seed)
    roll = PerformedRoll(
        source="prefab",
        notation=None,
        resolved_expression=expression,
        prefab_slug=prefab_slug,
        params=dict(params),
        seed=actual_seed,
        result=_execute(expression, actual_seed, settings, random),
        extras=extras,
    )
    _log_executed("prefab", prefab_slug, expression, roll.dice_count)
    return roll


def roll_pool(
    expression: str,
    rolls: list[int],
    total: int,
    seed: int | None,
    *,
    prefab_slug: str,
    params: Mapping[str, int | str],
    extras: dict[str, Any],
) -> PerformedRoll:
    actual_seed = resolve_seed(seed)
    result = {
        "groups": [
            {
                "label": expression,
                "sign": 1,
                "rolls": rolls,
                "kept": rolls,
                "dropped": [],
                "subtotal": sum(rolls),
            },
        ],
        "modifier": 0,
        "total": total,
    }
    roll = PerformedRoll(
        source="prefab",
        notation=None,
        resolved_expression=expression,
        prefab_slug=prefab_slug,
        params=dict(params),
        seed=actual_seed,
        result=result,
        extras=extras,
    )
    _log_executed("prefab", prefab_slug, expression, len(rolls))
    return roll
