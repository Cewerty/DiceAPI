from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from dice_api.shared.time import utcnow

MAX_SEED = 2**63 - 1


class RollRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notation: str | None = None
    prefab: str | None = None
    params: dict[str, int | str] = Field(default_factory=dict)
    seed: int | None = Field(default=None, ge=0, le=MAX_SEED)

    @model_validator(mode="after")
    def _exactly_one_source(self) -> RollRequest:
        if (self.notation is None) == (self.prefab is None):
            raise ValueError("Exactly one of 'notation' or 'prefab' is required")
        if self.notation is not None and self.params:
            raise ValueError("'params' is only allowed together with 'prefab'")
        return self


class ResultPayload(BaseModel):
    schema_version: int
    dicing_version: str
    result: dict[str, Any]
    extras: dict[str, Any] | None = None


class RollResponse(BaseModel):
    id: int | None
    source: Literal["notation", "prefab"]
    notation: str | None
    resolved_expression: str
    prefab_slug: str | None
    params: dict[str, int | str]
    seed: int
    result_payload: ResultPayload
    created_at: datetime


class RollListResponse(BaseModel):
    items: list[RollResponse]
    next_cursor: str | None


def now_utc() -> datetime:
    return utcnow()
