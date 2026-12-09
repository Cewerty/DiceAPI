import pytest

from dice_api.config import Settings
from dice_api.prefabs.registry import SYSTEM_PREFABS
from dice_api.prefabs.templates import ParamSpec, render, resolve_params, validate_template
from dice_api.rolls.random import DicingRandomStrategyFactory
from dice_api.shared.errors import AppError


@pytest.fixture
def settings() -> Settings:
    return Settings(app_env="test")


@pytest.fixture
def random() -> DicingRandomStrategyFactory:
    return DicingRandomStrategyFactory()


def test_render_substitutes_only_placeholders() -> None:
    assert render("{count}d6kh{keep}+{mod}", {"count": 4, "keep": 3, "mod": 2}) == "4d6kh3+2"
    assert render("{count}d6kh{keep}+{mod}", {"count": 4, "keep": 3, "mod": -2}) == "4d6kh3-2"


def test_validate_template_accepts_valid_template(
    settings: Settings,
    random: DicingRandomStrategyFactory,
) -> None:
    params = [ParamSpec("count", 1, 10, 4), ParamSpec("keep", 1, 10, 3)]

    validate_template("{count}d6kh{keep}", params, settings, random)


@pytest.mark.parametrize(
    ("template", "params"),
    [
        ("{count}d6}", [ParamSpec("count", 1, 10, 4)]),
        ("{count}d6", [ParamSpec("count", 1, 10, 4), ParamSpec("keep", 1, 10, 3)]),
        ("{count}d6kh{keep}+", [ParamSpec("count", 1, 10, 4), ParamSpec("keep", 1, 10, 3)]),
    ],
)
def test_validate_template_rejects_bad_templates(
    template: str,
    params: list[ParamSpec],
    settings: Settings,
    random: DicingRandomStrategyFactory,
) -> None:
    with pytest.raises(AppError) as exc_info:
        validate_template(template, params, settings, random)
    assert exc_info.value.slug == "validation-failed"


def test_resolve_params_fills_defaults_and_checks_range() -> None:
    params = [ParamSpec("count", 1, 10, 4), ParamSpec("keep", 1, 10, 3)]

    assert resolve_params(params, {}) == {"count": 4, "keep": 3}
    assert resolve_params(params, {"count": 2}) == {"count": 2, "keep": 3}
    with pytest.raises(AppError):
        resolve_params(params, {"count": 11})
    with pytest.raises(AppError):
        resolve_params(params, {"unknown": 1})
    with pytest.raises(AppError):
        resolve_params(params, {"count": True})


def test_system_registry_contains_all_v1_prefabs() -> None:
    assert set(SYSTEM_PREFABS) == {"dnd.ability-score", "dnd.attack", "wod.pool", "fate.4df"}


def test_attack_builds_advantage_expression(
    settings: Settings,
    random: DicingRandomStrategyFactory,
) -> None:
    roll = SYSTEM_PREFABS["dnd.attack"].build({"advantage": "adv", "modifier": 5}, 1, settings, random)

    assert roll.resolved_expression == "2d20kh1+5"
    assert roll.params == {"advantage": "adv", "modifier": 5}
    assert roll.prefab_slug == "dnd.attack"


def test_wod_pool_counts_successes(
    settings: Settings,
    random: DicingRandomStrategyFactory,
) -> None:
    roll = SYSTEM_PREFABS["wod.pool"].build({"dice": 10, "difficulty": 6}, 1, settings, random)
    extras = roll.extras or {}

    assert len(roll.result["groups"][0]["rolls"]) == 10
    assert extras["successes"] == sum(1 for value in roll.result["groups"][0]["rolls"] if value >= 6)
    assert extras["ones"] == sum(1 for value in roll.result["groups"][0]["rolls"] if value == 1)
    assert extras["botch"] == (extras["successes"] == 0 and extras["ones"] > 0)
    assert roll.result["total"] == extras["successes"]

    again = SYSTEM_PREFABS["wod.pool"].build({"dice": 10, "difficulty": 6}, 1, settings, random)
    assert again.result == roll.result


def test_fate_rolls_four_faces(
    settings: Settings,
    random: DicingRandomStrategyFactory,
) -> None:
    roll = SYSTEM_PREFABS["fate.4df"].build({"modifier": 2}, 1, settings, random)
    faces = (roll.extras or {})["faces"]

    assert len(faces) == 4
    assert all(-1 <= face <= 1 for face in faces)
    assert roll.result["total"] == sum(faces) + 2


def test_unknown_system_param_is_rejected(
    settings: Settings,
    random: DicingRandomStrategyFactory,
) -> None:
    with pytest.raises(AppError) as exc_info:
        SYSTEM_PREFABS["dnd.ability-score"].build({"oops": 1}, 1, settings, random)
    assert exc_info.value.slug == "validation-failed"
