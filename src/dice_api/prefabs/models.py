import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from dice_api.shared.models import Base
from dice_api.shared.time import utcnow


class CustomPrefab(Base):
    __tablename__ = "prefabs"
    __table_args__ = (Index("ix_prefabs_user_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)  # ty: ignore[unsound-assignment]
    user_id: Mapped[uuid.UUID] = mapped_column(  # ty: ignore[unsound-assignment]
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
    )
    system: Mapped[str] = mapped_column(String(16), default="generic")  # ty: ignore[unsound-assignment]
    name: Mapped[str] = mapped_column(String(200))  # ty: ignore[unsound-assignment]
    description: Mapped[str] = mapped_column(Text, default="")  # ty: ignore[unsound-assignment]
    template: Mapped[str] = mapped_column(Text)  # ty: ignore[unsound-assignment]
    params_schema: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    revision: Mapped[int] = mapped_column(Integer, default=1)  # ty: ignore[unsound-assignment]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        onupdate=utcnow,
    )
