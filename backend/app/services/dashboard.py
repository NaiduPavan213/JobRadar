from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.application import ApplicationStatus, JobApplication
from app.models.jobs import Job, SavedJob


async def get_summary(session: AsyncSession) -> dict[str, object]:
    recent_since = datetime.now(timezone.utc) - timedelta(days=7)
    total_jobs = await session.scalar(select(func.count()).select_from(Job)) or 0
    recent_jobs = (
        await session.scalar(
            select(func.count()).select_from(Job).where(Job.discovered_at >= recent_since)
        )
        or 0
    )
    saved_jobs = await session.scalar(select(func.count()).select_from(SavedJob)) or 0
    status_rows = (
        await session.execute(
            select(JobApplication.status, func.count(JobApplication.id)).group_by(
                JobApplication.status
            )
        )
    ).all()
    application_counts = {application_status: 0 for application_status in ApplicationStatus}
    application_counts.update(
        {application_status: count for application_status, count in status_rows}
    )
    return {
        "total_jobs": total_jobs,
        "recently_discovered_jobs": recent_jobs,
        "saved_jobs": saved_jobs,
        "application_counts": application_counts,
    }
