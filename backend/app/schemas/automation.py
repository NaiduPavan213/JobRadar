from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AutomationTriggerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_type: Literal["COLLECTION", "PROCESSING"] = "COLLECTION"
    source_id: UUID | None = None

    @model_validator(mode="after")
    def validate_source_scope(self) -> "AutomationTriggerRequest":
        if self.execution_type == "PROCESSING" and self.source_id is not None:
            raise ValueError("source_id is supported only for collection triggers")
        return self


class AutomationExecutionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    execution_type: str
    source_id: UUID | None
    status: str
    started_at: datetime
    completed_at: datetime | None
    fetched_count: int
    accepted_count: int
    duplicate_count: int
    processed_count: int
    failed_count: int
    retry_count: int
    error_details: str | None


class AutomationTriggerResponse(BaseModel):
    collection: AutomationExecutionRead | None = None
    processing: AutomationExecutionRead | None = None


class AutomationStatusRead(BaseModel):
    automation_enabled: bool
    scheduler_running: bool
    paused: bool
    schedules: dict[str, str]
    next_runs: dict[str, datetime | None]
    active_executions: list[AutomationExecutionRead]


class AutomationPauseResponse(BaseModel):
    paused: bool
    updated_at: datetime


class AutomationHistoryResponse(BaseModel):
    items: list[AutomationExecutionRead]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_pages: int = Field(ge=0)
