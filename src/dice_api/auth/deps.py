from __future__ import annotations

from typing import Annotated

from dishka.integrations.fastapi import FromDishka, inject
from fastapi import Depends, Request

from dice_api.auth import service
from dice_api.auth.models import User
from dice_api.auth.ports import WWW_AUTHENTICATE, PasswordHasher, TokenService
from dice_api.shared.di import SessionDep
from dice_api.shared.errors import AppError

_HEADER = "Authorization"
_BEARER = "bearer"

PasswordHasherDep = FromDishka[PasswordHasher]
TokenServiceDep = FromDishka[TokenService]


def _token(request: Request) -> str | None:
    scheme, _, token = request.headers.get(_HEADER, "").partition(" ")
    if scheme.lower() != _BEARER or not token:
        return None
    return token


async def _resolve_user(request: Request, session: SessionDep, tokens: TokenService) -> User:
    token = _token(request)
    if token is None:
        raise AppError("authentication-required", headers=WWW_AUTHENTICATE)
    user_id = tokens.decode_access(token)
    return await service.get_user(session, user_id)


@inject
async def current_user(request: Request, session: SessionDep, tokens: TokenServiceDep) -> User:
    return await _resolve_user(request, session, tokens)


@inject
async def optional_user(request: Request, session: SessionDep, tokens: TokenServiceDep) -> User | None:
    if request.headers.get(_HEADER) is None:
        return None
    return await _resolve_user(request, session, tokens)


CurrentUser = Annotated[User, Depends(current_user)]
OptionalUser = Annotated[User | None, Depends(optional_user)]
