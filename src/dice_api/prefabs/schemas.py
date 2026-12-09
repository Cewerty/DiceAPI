from __future__ import annotations

import uuid
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SystemName = Literal["dnd", "wod", "fate", "generic"]


class CustomParamSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    min: int
    max: int
    default: int

    @model_validator(mode="after")
    def _check_range(self) -> Self:
        if not self.min <= self.default <= self.max:
            raise ValueError("default must be between min and max")
        return self


class PrefabCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    system: SystemName = "generic"
    template: str = Field(min_length=1, max_length=512)
    params: list[CustomParamSpec] = Field(default_factory=list)


class PrefabUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    system: SystemName | None = None
    template: str | None = Field(default=None, min_length=1, max_length=512)
    params: list[CustomParamSpec] | None = None


class PrefabResponse(BaseModel):
    kind: Literal["system", "custom"]
    id: uuid.UUID | None
    slug: str | None
    system: SystemName
    name: str
    description: str
    params_schema: dict[str, object] | list[dict[str, object]]
    revision: int


class PrefabListResponse(BaseModel):
    items: list[PrefabResponse]
