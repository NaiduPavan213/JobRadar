from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class JobSourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    source_type: str
    base_url: str
    configuration: dict[str, Any]
    enabled: bool
    created_at: datetime
    updated_at: datetime
    currently_running: bool
    last_run_status: str | None
    last_run_at: datetime | None
    last_error: str | None
    last_successful_collection_at: datetime | None
    last_failed_collection_at: datetime | None
    consecutive_failures: int
    last_execution_status: str | None


class CollectionRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID | None
    status: str
    started_at: datetime
    completed_at: datetime | None
    fetched_count: int
    accepted_count: int
    duplicate_count: int
    failed_count: int
    retry_count: int
    error_message: str | None


class CollectionTriggerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: UUID | None = None


class CollectionTriggerResponse(BaseModel):
    runs: list[CollectionRunRead]
