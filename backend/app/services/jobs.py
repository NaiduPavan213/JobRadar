from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.jobs import Job, SavedJob
from app.schemas.jobs import JobListFilters


async def list_jobs(
    session: AsyncSession, filters: JobListFilters
) -> tuple[list[Job], int]:
    statement = select(Job)
    conditions = []

    if filters.search:
        term = f"%{filters.search.strip()}%"
        conditions.append(
            or_(
                Job.title.ilike(term),
                Job.company.ilike(term),
                Job.description.ilike(term),
            )
        )
    if filters.location:
        conditions.append(Job.location.ilike(f"%{filters.location.strip()}%"))
    if filters.experience_min is not None:
        conditions.append(
            or_(Job.experience_max.is_(None), Job.experience_max >= filters.experience_min)
        )
    if filters.experience_max is not None:
        conditions.append(
            or_(Job.experience_min.is_(None), Job.experience_min <= filters.experience_max)
        )
    if filters.work_mode:
        conditions.append(func.lower(Job.work_mode) == filters.work_mode.strip().lower())
    if filters.min_relevance_score is not None:
        conditions.append(Job.relevance_score >= filters.min_relevance_score)

    if conditions:
        statement = statement.where(*conditions)
    total = await session.scalar(select(func.count()).select_from(statement.subquery())) or 0

    if filters.sort == "relevance":
        statement = statement.order_by(
            Job.relevance_score.desc(),
            Job.posted_at.desc().nulls_last(),
            Job.discovered_at.desc(),
            Job.id,
        )
    else:
        statement = statement.order_by(
            Job.posted_at.desc().nulls_last(), Job.discovered_at.desc(), Job.id
        )

    statement = statement.offset((filters.page - 1) * filters.page_size).limit(
        filters.page_size
    )
    jobs = list((await session.scalars(statement)).all())
    return jobs, total


async def get_job(session: AsyncSession, job_id: UUID) -> Job:
    job = await session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job


async def save_job(session: AsyncSession, job_id: UUID) -> SavedJob:
    await get_job(session, job_id)
    statement = (
        insert(SavedJob)
        .values(job_id=job_id)
        .on_conflict_do_nothing(index_elements=[SavedJob.job_id])
    )
    await session.execute(statement)
    await session.commit()
    saved_job = await session.scalar(select(SavedJob).where(SavedJob.job_id == job_id))
    if saved_job is None:
        raise RuntimeError("Saved job was not available after the save operation")
    return saved_job


async def unsave_job(session: AsyncSession, job_id: UUID) -> None:
    await get_job(session, job_id)
    saved_job = await session.scalar(select(SavedJob).where(SavedJob.job_id == job_id))
    if saved_job is not None:
        await session.delete(saved_job)
        await session.commit()
