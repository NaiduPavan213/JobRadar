from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class JobSourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    source_type: str
    base_url: str
    enabled: bool
    created_at: datetime
    updated_at: datetime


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
    error_message: str | None
