from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.collection.config import source_configuration_for_response, source_url_for_response
from app.models.catalog import CollectionRun, JobSource


async def list_sources(session: AsyncSession) -> list[dict[str, object]]:
    last_run = (
        select(CollectionRun)
        .where(CollectionRun.source_id == JobSource.id)
        .order_by(CollectionRun.started_at.desc(), CollectionRun.id.desc())
        .limit(1)
    )
    statement = select(
        JobSource,
        last_run.with_only_columns(CollectionRun.status).scalar_subquery(),
        last_run.with_only_columns(CollectionRun.started_at).scalar_subquery(),
        last_run.with_only_columns(CollectionRun.error_message).scalar_subquery(),
        exists().where(
            CollectionRun.source_id == JobSource.id,
            CollectionRun.status == "RUNNING",
        ),
    ).order_by(JobSource.name, JobSource.id)

    source_rows = (await session.execute(statement)).all()
    return [
        {
            "id": source.id,
            "name": source.name,
            "source_type": source.source_type,
            "base_url": source_url_for_response(source.base_url),
            "configuration": source_configuration_for_response(source.configuration),
            "enabled": source.enabled,
            "created_at": source.created_at,
            "updated_at": source.updated_at,
            "last_run_status": last_status,
            "last_run_at": last_started_at,
            "last_error": (
                source.last_error
                if source.last_execution_status is not None
                else last_error
            ),
            "currently_running": currently_running,
            "last_successful_collection_at": source.last_successful_collection_at,
            "last_failed_collection_at": source.last_failed_collection_at,
            "consecutive_failures": source.consecutive_failures,
            "last_execution_status": source.last_execution_status,
        }
        for (
            source,
            last_status,
            last_started_at,
            last_error,
            currently_running,
        ) in source_rows
    ]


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


async def get_collection_run(session: AsyncSession, run_id: UUID) -> CollectionRun:
    run = await session.get(CollectionRun, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return run
