"""All settings come from environment variables (or backend/.env)."""
from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: SecretStr
    jwt_secret: SecretStr = Field(min_length=32)
    jwt_ttl_hours: int = 24
    mcp_allowed_hosts: str = ""
    # Order simulator: seconds spent in each status
    order_step_seconds: int = Field(default=60, gt=0)
    genie_enabled: bool = True
    llm_provider: str = ""
    demo_mode_enabled: bool = False
    gemini_api_key: SecretStr | None = None
    gemini_model: str = ""
    gemini_fallback_cooldown_seconds: int = Field(default=60, ge=5, le=300)
    llm_timeout_seconds: int = Field(default=60, ge=1, le=120)
    genie_max_tool_calls: int = Field(default=8, ge=1, le=32)
    genie_max_iterations: int = Field(default=6, ge=1, le=20)
    genie_max_history_messages: int = Field(default=20, ge=2, le=100)
    mcp_base_url: str = ""

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url.get_secret_value()
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix):]
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()
