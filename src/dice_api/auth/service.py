from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import structlog
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from dice_api.auth.models import RefreshToken, User
from dice_api.auth.ports import WWW_AUTHENTICATE, PasswordHasher, TokenPair, TokenService
from dice_api.shared.errors import AppError

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()


def _normalize_email(email: str) -> str:
    return email.strip().lower()


async def register(session: AsyncSession, email: str, password: str, hasher: PasswordHasher) -> User:
    normalized = _normalize_email(email)
    if await session.scalar(select(User.id).where(User.email == normalized)) is not None:
        raise AppError("email-already-exists")
    user = User(email=normalized, password_hash=hasher.hash(password))
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError("email-already-exists") from exc
    await session.refresh(user)
    return user


async def login(
    session: AsyncSession,
    email: str,
    password: str,
    hasher: PasswordHasher,
    tokens: TokenService,
) -> TokenPair:
    user = await session.scalar(select(User).where(User.email == _normalize_email(email)))
    password_hash = user.password_hash if user is not None else hasher.hash("dice-api-dummy-password")
    if not hasher.verify(password, password_hash) or user is None:
        raise AppError("invalid-credentials")
    return await _issue_pair(session, user.id, tokens)


async def _issue_pair(session: AsyncSession, user_id: UUID, tokens: TokenService) -> TokenPair:
    pair = tokens.create_pair(user_id)
    session.add(RefreshToken(jti=pair.refresh_jti, user_id=user_id, expires_at=pair.refresh_expires_at))
    await session.commit()
    return pair


async def _reject_reuse(session: AsyncSession, user_id: UUID, now: datetime) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now),
    )
    await session.commit()
    logger.warning("refresh_token_reused", security_event=True)


async def refresh(session: AsyncSession, token: str, tokens: TokenService) -> TokenPair:
    user_id, jti = tokens.decode_refresh(token)
    now = datetime.now(UTC)
    stored = await session.get(RefreshToken, jti)
    if stored is None or stored.user_id != user_id:
        raise AppError("invalid-refresh-token")
    if stored.revoked_at is not None:
        await _reject_reuse(session, stored.user_id, now)
        raise AppError("refresh-token-reused")

    claimed = await session.execute(
        update(RefreshToken)
        .where(RefreshToken.jti == jti, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
        .returning(RefreshToken.jti),
    )
    if claimed.first() is None:
        await _reject_reuse(session, stored.user_id, now)
        raise AppError("refresh-token-reused")
    return await _issue_pair(session, user_id, tokens)


async def logout(session: AsyncSession, token: str, tokens: TokenService) -> None:
    _user_id, jti = tokens.decode_refresh(token)
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.jti == jti, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC)),
    )
    await session.commit()


async def get_user(session: AsyncSession, user_id: UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise AppError("authentication-required", headers=WWW_AUTHENTICATE)
    return user
