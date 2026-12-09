from uuid import uuid4

import pytest
from joserfc import jwt as jose_jwt
from joserfc.jwk import OctKey

from dice_api.auth.adapters.jwt import JoserfcTokenService
from dice_api.config import Settings
from dice_api.shared.errors import AppError


@pytest.fixture
def settings() -> Settings:
    return Settings(app_env="test", jwt_secret="j" * 32, jwt_access_ttl=60, jwt_refresh_ttl=120)


def test_access_roundtrip(settings: Settings) -> None:
    user_id = uuid4()
    tokens = JoserfcTokenService(settings)
    pair = tokens.create_pair(user_id)

    assert tokens.decode_access(pair.access_token) == user_id
    assert tokens.decode_refresh(pair.refresh_token) == (user_id, pair.refresh_jti)


def test_access_token_has_jti(settings: Settings) -> None:
    pair = JoserfcTokenService(settings).create_pair(uuid4())
    key = OctKey.import_key(settings.jwt_secret)

    claims = jose_jwt.decode(pair.access_token, key, algorithms=["HS256"]).claims

    assert claims["jti"]


def test_expired_access_token(settings: Settings) -> None:
    settings.jwt_access_ttl = -1
    tokens = JoserfcTokenService(settings)
    pair = tokens.create_pair(uuid4())

    with pytest.raises(AppError) as exc_info:
        tokens.decode_access(pair.access_token)
    assert exc_info.value.slug == "token-expired"
    assert exc_info.value.headers["WWW-Authenticate"] == "Bearer"


def test_refresh_token_is_not_an_access_token(settings: Settings) -> None:
    tokens = JoserfcTokenService(settings)
    pair = tokens.create_pair(uuid4())

    with pytest.raises(AppError) as exc_info:
        tokens.decode_access(pair.refresh_token)
    assert exc_info.value.slug == "authentication-required"


def test_access_token_is_not_a_refresh_token(settings: Settings) -> None:
    tokens = JoserfcTokenService(settings)
    pair = tokens.create_pair(uuid4())

    with pytest.raises(AppError) as exc_info:
        tokens.decode_refresh(pair.access_token)
    assert exc_info.value.slug == "invalid-refresh-token"


def test_token_signed_with_another_secret_is_rejected(settings: Settings) -> None:
    pair = JoserfcTokenService(settings).create_pair(uuid4())
    other = Settings(app_env="test", jwt_secret="k" * 32)

    with pytest.raises(AppError):
        JoserfcTokenService(other).decode_access(pair.access_token)
