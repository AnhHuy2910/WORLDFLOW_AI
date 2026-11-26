from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    environment: Literal["development", "test", "production"] = "production"
    # Real-player analytics/personalization is disabled until the deployment
    # explicitly identifies its source namespace.
    analytics_source_namespace: Literal[
        "production", "synthetic", "browser_test", "unknown"
    ] = "unknown"
    enable_ephemeral_evidence_key: bool = False
    database_url: str = "postgresql+psycopg://localhost/wordflow"
    cookie_secure: bool = False
    allowed_origins: list[str] = ["http://localhost:8000", "http://127.0.0.1:8000", "https://worldflow-ai-history-lilac.vercel.app"]
    policy: Literal["fixed", "rule"] = "fixed"
    cold_start_difficulty: int = Field(default=3, ge=1, le=5)
    session_hours: int = Field(default=24, ge=1, le=168)
    auth_rate_limit: int = Field(default=20, ge=1)
    max_elapsed_ms: int = Field(default=86400000, ge=1, le=2147483647)
    research_consent_policy_version: str = Field(
        default="research-v1", min_length=1, max_length=64
    )
    product_personalization_consent_policy_version: str = Field(
        default="product-personalization-v1", min_length=1, max_length=64
    )
    # Legacy Research export compatibility; do not use for product consent.
    consent_version: str = "research-v1"


@lru_cache
def get_settings() -> Settings:
    return Settings()
