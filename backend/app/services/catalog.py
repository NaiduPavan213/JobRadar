from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.catalog import CollectionRun, JobSource


async def list_sources(session: AsyncSession) -> list[JobSource]:
    return list(
        (
            await session.scalars(
                select(JobSource).order_by(JobSource.name, JobSource.id)
            )
        ).all()
    )


async def list_collection_runs(
    session: AsyncSession, page: int, page_size: int
) -> tuple[list[CollectionRun], int]:
    total = await session.scalar(select(func.count()).select_from(CollectionRun)) or 0
    statement = (
        select(CollectionRun)
        .order_by(CollectionRun.started_at.desc(), CollectionRun.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    runs = list((await session.scalars(statement)).all())
    return runs, total
