from hypothesis import given, settings
from hypothesis import strategies as st

from dice_api.config import Settings
from dice_api.rolls.random import DicingRandomStrategyFactory
from dice_api.rolls.service import roll_notation


@settings(max_examples=50, deadline=None)
@given(seed=st.integers(min_value=0, max_value=2**63 - 1))
def test_same_seed_produces_identical_payload(seed: int) -> None:
    config = Settings(app_env="test")
    factory = DicingRandomStrategyFactory()

    first = roll_notation("4d6kh3+2", seed, config, factory)
    second = roll_notation("4d6kh3+2", seed, config, factory)

    assert first.payload() == second.payload()
    assert first.seed == second.seed == seed
