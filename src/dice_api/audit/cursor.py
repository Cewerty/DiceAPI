"""Opaque history cursor: base64url(JSON(id + filters fingerprint))."""

from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from dice_api.shared.errors import AppError


@dataclass(frozen=True, slots=True)
class HistoryFilters:
    source: str | None = None
    prefab_slug: str | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    sort: Literal["-created_at", "created_at"] = "-created_at"

    def fingerprint(self) -> dict[str, str | None]:
        return {
            "source": self.source,
            "prefab_slug": self.prefab_slug,
            "created_from": _isoformat(self.created_from),
            "created_to": _isoformat(self.created_to),
            "sort": self.sort,
        }


def _isoformat(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def encode_cursor(last_id: int, filters: HistoryFilters) -> str:
    payload = {"id": last_id, **filters.fingerprint()}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def decode_cursor(cursor: str, filters: HistoryFilters) -> int:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except (binascii.Error, ValueError, TypeError) as exc:
        raise AppError("invalid-cursor") from exc
    if not isinstance(payload, dict):
        raise AppError("invalid-cursor")
    last_id = payload.pop("id", None)
    if not isinstance(last_id, int) or payload != filters.fingerprint():
        raise AppError("invalid-cursor")
    return last_id
