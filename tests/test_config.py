import pytest
from pydantic import ValidationError

from dice_api.config import Settings


def test_prod_rejects_dev_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(app_env="prod", jwt_secret="dev-only-change-me")


def test_prod_rejects_short_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(app_env="prod", jwt_secret="short-secret")


def test_prod_accepts_strong_secret() -> None:
    settings = Settings(app_env="prod", jwt_secret="x" * 32)

    assert settings.jwt_secret == "x" * 32
