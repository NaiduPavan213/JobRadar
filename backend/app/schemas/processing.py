from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ProcessingTriggerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_size: int | None = Field(default=None, ge=1, le=500)


class ProcessingRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: str
    started_at: datetime
    completed_at: datetime | None
    batch_size: int
    fetched_count: int
    processed_count: int
    duplicate_count: int
    failed_count: int
    retry_count: int
    skipped_count: int
    error_message: str | None