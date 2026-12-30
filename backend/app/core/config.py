from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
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
    automation_enabled: bool = True
    collection_interval_hours: int = Field(default=2, ge=1, le=168)
    source_health_interval_hours: int = Field(default=6, ge=1, le=168)
    automation_cleanup_interval_hours: int = Field(default=24, ge=1, le=168)
    automation_execution_retention_days: int = Field(default=30, ge=1, le=3650)
    automation_shutdown_timeout_seconds: float = Field(default=30, gt=0, le=300)
    processing_batch_size: int = Field(default=100, ge=1, le=500)
    processing_max_attempts: int = Field(default=3, ge=1, le=10)
    processing_weight_technology: float = Field(default=30, gt=0, le=100)
    processing_weight_experience: float = Field(default=25, gt=0, le=100)
    processing_weight_role: float = Field(default=20, gt=0, le=100)
    processing_weight_location: float = Field(default=15, gt=0, le=100)
    processing_weight_freshness: float = Field(default=10, gt=0, le=100)

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @model_validator(mode="after")
    def validate_processing_weights(self) -> "Settings":
        weights = (
            self.processing_weight_technology,
            self.processing_weight_experience,
            self.processing_weight_role,
            self.processing_weight_location,
            self.processing_weight_freshness,
        )
        if sum(weights) <= 0:
            raise ValueError("At least one processing score weight must be positive")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
