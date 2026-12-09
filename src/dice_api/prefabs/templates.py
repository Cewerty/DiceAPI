"""Structural (no string interpolation) rendering of custom prefab templates."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from dice_api.rolls.service import validate_expression
from dice_api.shared.errors import AppError

if TYPE_CHECKING:
    from dice_api.config import Settings
    from dice_api.rolls.ports import RandomStrategyFactory

_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")
_TOKEN = re.compile(r"(\+)?\{([a-z][a-z0-9_]*)\}")
MAX_PARAMS = 20


@dataclass(frozen=True, slots=True)
class ParamSpec:
    name: str
    min: int
    max: int
    default: int


def validation_error(loc: list[str], message: str, code: str = "prefab-invalid") -> AppError:
    return AppError("validation-failed", extensions={"errors": [{"loc": ["body", *loc], "msg": message, "code": code}]})


def render(template: str, values: dict[str, int]) -> str:
    def substitute(match: re.Match[str]) -> str:
        plus, name = match.group(1), match.group(2)
        value = values[name]
        # "+{mod}" with a negative value must become "-N", not "+-N".
        return str(value) if plus and value < 0 else f"{plus or ''}{value}"

    return _TOKEN.sub(substitute, template)


def validate_template(
    template: str,
    params: list[ParamSpec],
    settings: Settings,
    random: RandomStrategyFactory,
) -> None:
    if len(params) > MAX_PARAMS:
        raise validation_error(["params"], f"At most {MAX_PARAMS} parameters are allowed.")
    names = _PLACEHOLDER.findall(template)
    leftover = _PLACEHOLDER.sub("", template)
    if "{" in leftover or "}" in leftover:
        raise validation_error(["template"], "Template may only contain simple {name} placeholders.")
    declared = {param.name for param in params}
    if set(names) != declared:
        raise validation_error(["template"], "Template placeholders must match declared parameters exactly.")
    if len(declared) != len(params):
        raise validation_error(["params"], "Parameter names must be unique.")

    defaults = {param.name: param.default for param in params}
    candidates = [defaults, {param.name: param.min for param in params}, {param.name: param.max for param in params}]
    seen: set[tuple[tuple[str, int], ...]] = set()
    for values in candidates:
        key = tuple(sorted(values.items()))
        if key in seen:
            continue
        seen.add(key)
        try:
            validate_expression(render(template, values), settings, random)
        except AppError as exc:
            raise validation_error(
                ["template"],
                f"Template does not produce a valid dice expression: {exc.detail}",
            ) from exc


def resolve_params(params: list[ParamSpec], values: dict[str, Any]) -> dict[str, int]:
    declared = {param.name: param for param in params}
    unknown = set(values) - set(declared)
    if unknown:
        name = min(unknown)
        raise validation_error(["params", name], "Unknown parameter.")
    resolved: dict[str, int] = {}
    for name, spec in declared.items():
        value = values.get(name, spec.default)
        if isinstance(value, bool) or not isinstance(value, int):
            raise validation_error(["params", name], "Input should be a valid integer.")
        if value < spec.min or value > spec.max:
            raise validation_error(["params", name], f"Value must be between {spec.min} and {spec.max}.")
        resolved[name] = value
    return resolved
