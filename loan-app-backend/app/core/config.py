"""Application configuration loaded exclusively from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    environment: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "Meridian Credit Application Backend"
    debug: bool = False

    # Consistent async MySQL 8 driver (mysql+aiomysql) — no sync driver mixing
    database_url: str | None = Field(default=None, alias="DATABASE_URL")
    test_database_url: str | None = Field(default=None, alias="TEST_DATABASE_URL")
    db_pool_size: int = Field(default=3, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=2, alias="DB_MAX_OVERFLOW")
    db_ssl_mode: Literal["disabled", "required"] = Field(default="disabled", alias="DB_SSL_MODE")
    db_ssl_ca_path: str | None = Field(default=None, alias="DB_SSL_CA_PATH")
    db_echo: bool = False

    # JWT & Session settings (no hardcoded fallback secret in production)
    jwt_secret_key: str | None = Field(default=None, alias="JWT_SECRET_KEY")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    cookie_secure: bool = True
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    refresh_cookie_name: str = "meridian_refresh_token"

    # Failed login lockout policy
    max_failed_login_attempts: int = 5
    login_lockout_minutes: int = 15

    # CORS allowlist
    cors_allowed_origins: str = "http://localhost:5500,http://127.0.0.1:5500"

    # Existing external ML API (preserved untouched)
    ml_api_base_url: str = "https://loan-risk-api-g7ij.onrender.com"

    # Document storage path
    upload_storage_dir: str = str(BASE_DIR / "var" / "uploads")

    # Safe development seed flags
    allow_demo_seed: bool = False
    demo_seed_password: str | None = None

    @field_validator("database_url", "test_database_url")
    @classmethod
    def validate_aiomysql_driver(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        v = value.strip()
        if not v.startswith("mysql+aiomysql://"):
            raise ValueError("Database URL must use the asynchronous mysql+aiomysql:// driver")
        return v

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    def require_database_url(self) -> str:
        if not self.database_url:
            raise RuntimeError("DATABASE_URL environment variable is not configured.")
        return self.database_url

    def require_jwt_secret(self) -> str:
        if not self.jwt_secret_key or len(self.jwt_secret_key.strip()) < 32:
            raise RuntimeError(
                "JWT_SECRET_KEY must be set via environment variable (minimum 32 characters)."
            )
        return self.jwt_secret_key.strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
