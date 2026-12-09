from __future__ import annotations

from dishka import Provider, Scope, provide

from dice_api.auth.adapters.argon2 import Argon2PasswordHasher
from dice_api.auth.adapters.jwt import JoserfcTokenService
from dice_api.auth.ports import PasswordHasher, TokenService
from dice_api.config import Settings


class AuthProvider(Provider):
    scope = Scope.APP

    @provide
    def password_hasher(self) -> PasswordHasher:
        return Argon2PasswordHasher()

    @provide
    def token_service(self, settings: Settings) -> TokenService:
        return JoserfcTokenService(settings)
