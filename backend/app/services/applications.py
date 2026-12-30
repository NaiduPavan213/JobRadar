from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.application import ApplicationStatus, JobApplication
from app.models.jobs import Job
from app.schemas.applications import ApplicationCreate, ApplicationUpdate


async def list_applications(
    session: AsyncSession, page: int, page_size: int
) -> tuple[list[JobApplication], int]:
    total = await session.scalar(select(func.count()).select_from(JobApplication)) or 0
    statement = (
        select(JobApplication)
        .options(selectinload(JobApplication.job))
        .order_by(JobApplication.updated_at.desc(), JobApplication.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    applications = list((await session.scalars(statement)).all())
    return applications, total


async def create_application(
    session: AsyncSession, application_in: ApplicationCreate
) -> JobApplication:
    if await session.get(Job, application_in.job_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    applied_at = application_in.applied_at
    if application_in.status == ApplicationStatus.APPLIED and applied_at is None:
        applied_at = datetime.now(timezone.utc)
    application = JobApplication(
        job_id=application_in.job_id,
        status=application_in.status,
        applied_at=applied_at,
        notes=application_in.notes,
    )
    session.add(application)
    await session.commit()
    created_application = await session.scalar(
        select(JobApplication)
        .options(selectinload(JobApplication.job))
        .where(JobApplication.id == application.id)
    )
    if created_application is None:
        raise RuntimeError("Application was not available after creation")
    return created_application


async def update_application(
    session: AsyncSession, application_id: UUID, application_in: ApplicationUpdate
) -> JobApplication:
    application = await session.get(JobApplication, application_id)
    if application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Application not found"
        )

    changes = application_in.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(application, field, value)
    if (
        application.status == ApplicationStatus.APPLIED
        and application.applied_at is None
        and "applied_at" not in changes
    ):
        application.applied_at = datetime.now(timezone.utc)

    await session.commit()
    updated_application = await session.scalar(
        select(JobApplication)
        .options(selectinload(JobApplication.job))
        .where(JobApplication.id == application.id)
    )
    if updated_application is None:
        raise RuntimeError("Application was not available after update")
    return updated_application
