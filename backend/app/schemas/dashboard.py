from pydantic import BaseModel, Field

from app.models.application import ApplicationStatus


class DashboardSummary(BaseModel):
    total_jobs: int = Field(ge=0)
    recently_discovered_jobs: int = Field(ge=0)
    saved_jobs: int = Field(ge=0)
    application_counts: dict[ApplicationStatus, int]
