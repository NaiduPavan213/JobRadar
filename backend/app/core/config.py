from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    app_name: str = "JobRadar"
    database_url: str = "postgresql+asyncpg://localhost:5432/jobradar"
    cors_origins: str = "http://localhost:5173"
    collection_connect_timeout_seconds: float = Field(default=5.0, gt=0, le=120)
    collection_read_timeout_seconds: float = Field(default=20.0, gt=0, le=300)
    collection_write_timeout_seconds: float = Field(default=10.0, gt=0, le=120)
    collection_pool_timeout_seconds: float = Field(default=5.0, gt=0, le=120)
    collection_max_response_bytes: int = Field(default=2_000_000, ge=1_024)
    collection_max_retries: int = Field(default=3, ge=0, le=8)
    collection_retry_backoff_seconds: float = Field(default=0.5, ge=0, le=60)
    collection_max_concurrency: int = Field(default=5, ge=1, le=50)

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
