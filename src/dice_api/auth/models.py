import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from dice_api.shared.models import Base
from dice_api.shared.time import utcnow


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)  # ty: ignore[unsound-assignment]
    email: Mapped[str] = mapped_column(String(320), unique=True)  # ty: ignore[unsound-assignment]
    password_hash: Mapped[str] = mapped_column(String(255))  # ty: ignore[unsound-assignment]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
    )


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    jti: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)  # ty: ignore[unsound-assignment]
    user_id: Mapped[uuid.UUID] = mapped_column(  # ty: ignore[unsound-assignment]
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
    )
