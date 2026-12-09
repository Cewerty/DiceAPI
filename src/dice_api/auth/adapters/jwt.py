from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, cast
from uuid import UUID, uuid4

from joserfc import jwt
from joserfc.errors import ExpiredTokenError
from joserfc.jwk import OctKey
from joserfc.jwt import JWTClaimsRegistry

from dice_api.auth.ports import WWW_AUTHENTICATE, TokenPair
from dice_api.shared.errors import AppError

if TYPE_CHECKING:
    from dice_api.config import Settings

_ALGORITHM = "HS256"
_CLAIMS_REGISTRY = JWTClaimsRegistry(exp={"essential": True}, sub={"essential": True})


class JoserfcTokenService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._key = OctKey.import_key(settings.jwt_secret)

    def _encode(self, payload: dict[str, object]) -> str:
        return jwt.encode({"alg": _ALGORITHM}, payload, self._key, algorithms=[_ALGORITHM])

    def _decode(self, token: str) -> dict[str, object]:
        claims = jwt.decode(token, self._key, algorithms=[_ALGORITHM]).claims
        _CLAIMS_REGISTRY.validate(claims)
        return cast("dict[str, object]", claims)

    def create_pair(self, user_id: UUID) -> TokenPair:
        now = datetime.now(UTC)
        refresh_jti = uuid4()
        refresh_expires_at = now + timedelta(seconds=self._settings.jwt_refresh_ttl)
        access_token = self._encode(
            {
                "sub": str(user_id),
                "type": "access",
                "jti": str(uuid4()),
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(seconds=self._settings.jwt_access_ttl)).timestamp()),
            },
        )
        refresh_token = self._encode(
            {
                "sub": str(user_id),
                "type": "refresh",
                "jti": str(refresh_jti),
                "iat": int(now.timestamp()),
                "exp": int(refresh_expires_at.timestamp()),
            },
        )
        return TokenPair(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=self._settings.jwt_access_ttl,
            refresh_jti=refresh_jti,
            refresh_expires_at=refresh_expires_at,
        )

    def decode_access(self, token: str) -> UUID:
        try:
            claims = self._decode(token)
        except ExpiredTokenError as exc:
            raise AppError("token-expired", headers=WWW_AUTHENTICATE) from exc
        except Exception as exc:
            raise AppError("authentication-required", headers=WWW_AUTHENTICATE) from exc
        if claims.get("type") != "access":
            raise AppError("authentication-required", headers=WWW_AUTHENTICATE)
        return _subject(claims)

    def decode_refresh(self, token: str) -> tuple[UUID, UUID]:
        try:
            claims = self._decode(token)
        except Exception as exc:
            raise AppError("invalid-refresh-token") from exc
        if claims.get("type") != "refresh":
            raise AppError("invalid-refresh-token")
        try:
            return UUID(str(claims["sub"])), UUID(str(claims["jti"]))
        except (KeyError, ValueError) as exc:
            raise AppError("invalid-refresh-token") from exc


def _subject(claims: dict[str, object]) -> UUID:
    try:
        return UUID(str(claims["sub"]))
    except (KeyError, ValueError) as exc:
        raise AppError("authentication-required", headers=WWW_AUTHENTICATE) from exc
