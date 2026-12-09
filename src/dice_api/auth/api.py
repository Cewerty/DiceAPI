from __future__ import annotations

from dishka.integrations.fastapi import inject
from fastapi import APIRouter, Request, Response

from dice_api.auth import service
from dice_api.auth.deps import CurrentUser, PasswordHasherDep, TokenServiceDep
from dice_api.auth.schemas import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from dice_api.shared.di import SessionDep, SettingsDep
from dice_api.shared.errors import problem_responses
from dice_api.shared.redis import enforce_auth_rate_limit, enforce_read_rate_limit

router = APIRouter(
    prefix="/api/v1",
    tags=["auth"],
    responses=problem_responses(400, 401, 404, 409, 422, 429, 500, 503),
)


@router.post("/auth/register", status_code=201, response_model=UserResponse)
@inject
async def register(
    body: RegisterRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    hasher: PasswordHasherDep,
) -> UserResponse:
    await enforce_auth_rate_limit(request, settings)
    user = await service.register(session, body.email, body.password, hasher)
    return UserResponse.model_validate(user)


@router.post("/auth/login", response_model=TokenResponse)
@inject
async def login(
    body: LoginRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    hasher: PasswordHasherDep,
    tokens: TokenServiceDep,
) -> TokenResponse:
    await enforce_auth_rate_limit(request, settings)
    pair = await service.login(session, body.email, body.password, hasher, tokens)
    return TokenResponse.from_pair(pair)


@router.post("/auth/refresh", response_model=TokenResponse)
@inject
async def refresh(
    body: RefreshRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    tokens: TokenServiceDep,
) -> TokenResponse:
    await enforce_auth_rate_limit(request, settings)
    pair = await service.refresh(session, body.refresh_token, tokens)
    return TokenResponse.from_pair(pair)


@router.post("/auth/logout", status_code=204, response_model=None)
@inject
async def logout(
    body: RefreshRequest,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    tokens: TokenServiceDep,
) -> Response:
    await enforce_auth_rate_limit(request, settings)
    await service.logout(session, body.refresh_token, tokens)
    return Response(status_code=204)


@router.get("/users/me", response_model=UserResponse)
@inject
async def me(request: Request, user: CurrentUser, settings: SettingsDep) -> UserResponse:
    await enforce_read_rate_limit(request, user, settings)
    return UserResponse.model_validate(user)
