from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class JobListFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    search: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=300)
    experience_min: int | None = Field(default=None, ge=0, le=80)
    experience_max: int | None = Field(default=None, ge=0, le=80)
    work_mode: str | None = Field(default=None, max_length=50)
    min_relevance_score: float | None = Field(default=None, ge=0)
    sort: Literal["newest", "relevance"] = "newest"

    @model_validator(mode="after")
    def validate_experience_range(self) -> "JobListFilters":
        if (
            self.experience_min is not None
            and self.experience_max is not None
            and self.experience_min > self.experience_max
        ):
            raise ValueError("experience_min must not exceed experience_max")
        return self


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    company: str
    location: str
    work_mode: str | None
    employment_type: str | None
    experience_min: int | None
    experience_max: int | None
    description: str
    skills: list[str]
    application_url: str | None
    canonical_url: str | None
    posted_at: datetime | None
    discovered_at: datetime
    relevance_score: float
    primary_category: str | None
    secondary_tags: list[str]
    experience_category: str | None
    score_breakdown: dict[str, float]
    score_reasons: list[str]
    processed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SavedJobRead(BaseModel):
    job_id: UUID
    saved_at: datetime
    is_saved: bool = True
