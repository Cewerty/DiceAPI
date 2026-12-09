import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from dice_api.shared.models import Base
from dice_api.shared.time import utcnow


class Roll(Base):
    __tablename__ = "rolls"
    __table_args__ = (Index("ix_rolls_user_id_id", "user_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)  # ty: ignore[unsound-assignment]
    user_id: Mapped[uuid.UUID] = mapped_column(  # ty: ignore[unsound-assignment]
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
    )
    source: Mapped[str] = mapped_column(String(16))  # ty: ignore[unsound-assignment]
    notation: Mapped[str | None] = mapped_column(Text, default=None)  # ty: ignore[unsound-assignment]
    resolved_expression: Mapped[str] = mapped_column(Text)  # ty: ignore[unsound-assignment]
    prefab_slug: Mapped[str | None] = mapped_column(String(255), default=None)  # ty: ignore[unsound-assignment]
    prefab_revision: Mapped[int | None] = mapped_column(default=None)  # ty: ignore[unsound-assignment]
    params: Mapped[dict[str, int | str]] = mapped_column(JSONB, default=dict)  # ty: ignore[unsound-assignment]
    seed: Mapped[int] = mapped_column(BigInteger)  # ty: ignore[unsound-assignment]
    result_payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
    )


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    user_id: Mapped[uuid.UUID] = mapped_column(  # ty: ignore[unsound-assignment]
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    key: Mapped[str] = mapped_column(String(255), primary_key=True)  # ty: ignore[unsound-assignment]
    request_hash: Mapped[str] = mapped_column(String(64))  # ty: ignore[unsound-assignment]
    roll_id: Mapped[int | None] = mapped_column(  # ty: ignore[unsound-assignment]
        BigInteger,
        ForeignKey("rolls.id"),
        default=None,
    )
    response: Mapped[dict[str, Any] | None] = mapped_column(JSONB, default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        index=True,
    )
