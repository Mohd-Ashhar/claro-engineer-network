"""Application settings, read from the environment.

Every variable is prefixed CLARO_, except the two provider keys, so that values
exported for other projects on the same machine are never picked up.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = BACKEND_ROOT / "config"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CLARO_", env_file=BACKEND_ROOT.parent / ".env", extra="ignore", populate_by_name=True
    )

    env: Literal["local", "test", "production"] = "local"
    log_level: str = "INFO"

    database_url: str
    supabase_url: str
    # The address in issued tokens, when the API reaches Supabase by another route.
    supabase_public_url: str | None = None
    app_secret: SecretStr = Field(min_length=32)
    public_base_url: str = "http://localhost:3100"

    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    tavily_api_key: SecretStr | None = Field(default=None, validation_alias="TAVILY_API_KEY")

    model_default: str = "claude-haiku-5-5"
    model_extraction: str | None = None
    model_verification: str | None = None
    model_campaign: str | None = None

    # Model and search cost together. A run stops before its next paid call.
    max_run_cost_usd: Decimal = Decimal("1.00")

    # Development only: keep search results on disk so that a repeated query costs nothing.
    search_cache_dir: Path | None = None

    retention_days: int = 30
    worker_poll_seconds: float = 2.0
    run_lease_seconds: int = 60
    outbox_max_attempts: int = 8

    @field_validator("search_cache_dir", mode="before")
    @classmethod
    def _empty_means_off(cls, value: object) -> object:
        # An empty path would otherwise be the current folder.
        return value or None

    @property
    def token_issuer(self) -> str:
        return f"{(self.supabase_public_url or self.supabase_url).rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
