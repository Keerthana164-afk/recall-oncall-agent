from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "RECALL API"
    app_env: str = "development"
    database_url: str = "sqlite:///./recall.db"
    llm_provider: str = "fallback"
    groq_api_key: SecretStr | None = None
    groq_primary_model: str = "openai/gpt-oss-120b"
    groq_fallback_model: str = "openai/gpt-oss-20b"
    hindsight_api_key: SecretStr | None = None
    hindsight_base_url: str | None = None
    hindsight_bank_id: str | None = None

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
