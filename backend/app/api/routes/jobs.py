from math import ceil
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.jobs import Job, SavedJob
from app.schemas.common import PaginatedResponse
from app.schemas.jobs import JobListFilters, JobRead, SavedJobRead
from app.services import jobs as job_service

router = APIRouter()


@router.get("", response_model=PaginatedResponse[JobRead])
async def list_jobs(
    filters: Annotated[JobListFilters, Query()],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> PaginatedResponse[JobRead]:
    jobs, total = await job_service.list_jobs(session, filters)
    return PaginatedResponse[JobRead](
        items=jobs,
        total=total,
        page=filters.page,
        page_size=filters.page_size,
        total_pages=ceil(total / filters.page_size),
    )


@router.get("/{job_id}", response_model=JobRead)
async def get_job(
    job_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Job:
    return await job_service.get_job(session, job_id)


@router.post(
    "/{job_id}/save",
    response_model=SavedJobRead,
    status_code=status.HTTP_200_OK,
)
async def save_job(
    job_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> SavedJob:
    saved_job = await job_service.save_job(session, job_id)
    return SavedJobRead(job_id=saved_job.job_id, saved_at=saved_job.saved_at)


@router.delete("/{job_id}/save", status_code=status.HTTP_204_NO_CONTENT)
async def unsave_job(
    job_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    await job_service.unsave_job(session, job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
