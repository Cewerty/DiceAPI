from __future__ import annotations

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_JWT_SECRETS = {
    "dev-only-change-me",
    "change-me",
    "change-me-please-32-bytes-minimum",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["local", "test", "prod"] = "local"
    log_format: Literal["json", "text"] = "json"

    database_url: str = "postgresql+asyncpg://dice:dice@localhost:5432/dice"
    jwt_secret: str = "dev-only-change-me"  # noqa: S105  (dev default; prod must override)
    jwt_access_ttl: int = Field(default=1800, gt=0)
    jwt_refresh_ttl: int = Field(default=1_209_600, gt=0)
    idempotency_ttl: int = Field(default=86_400, gt=0)
    idempotency_inflight_ttl: int = Field(default=60, gt=0)

    redis_url: str = "redis://localhost:6379/0"
    roll_cache_ttl: int = Field(default=3600, gt=0)
    anon_roll_cache_ttl: int = Field(default=600, gt=0)
    rate_limit_anon_per_min: int = Field(default=20, gt=0)
    rate_limit_user_per_min: int = Field(default=120, gt=0)
    rate_limit_read_per_min: int = Field(default=300, gt=0)
    rate_limit_auth_per_min: int = Field(default=30, gt=0)
    rate_limit_prefab_write_per_min: int = Field(default=30, gt=0)

    @model_validator(mode="after")
    def _validate_prod_secret(self) -> Self:
        if self.app_env == "prod" and (self.jwt_secret in _INSECURE_JWT_SECRETS or len(self.jwt_secret) < 32):
            raise ValueError("JWT_SECRET must be a strong value (>=32 chars) when APP_ENV=prod")
        return self

    dice_max_notation_length: int = Field(default=128, gt=0)
    dice_max_literal_digits: int = Field(default=9, gt=0)
    dice_max_dice_per_group: int = Field(default=100, gt=0)
    dice_max_total_dice: int = Field(default=200, gt=0)
    dice_max_sides: int = Field(default=1000, gt=0)
    dice_max_groups: int = Field(default=20, gt=0)
    dice_max_modifier_abs: int = Field(default=1_000_000, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
