import asyncio
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.models.application import ApplicationStatus, JobApplication
from app.models.catalog import CollectionRun, JobSource, RawJob
from app.models.jobs import Job, JobSourceMapping, SavedJob
from tests.helpers import make_job, save_records


def test_uuid_primary_keys_and_unique_source_mapping(
    database_engine: AsyncEngine, clean_test_database: None
) -> None:
    source = JobSource(
        name="Example source",
        source_type="career_site",
        base_url="https://example.test",
    )
    first_job = make_job()
    second_job = make_job(title="Platform Engineer")
    source_id, first_job_id, second_job_id = save_records(
        database_engine, source, first_job, second_job
    )
    assert isinstance(source_id, UUID)
    assert isinstance(first_job_id, UUID)
    assert isinstance(second_job_id, UUID)

    async def insert_duplicate_mapping() -> None:
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as session:
            session.add_all(
                [
                    JobSourceMapping(
                        job_id=first_job_id,
                        source_id=source_id,
                        external_id="source-job-1",
                        source_url="https://example.test/1",
                    ),
                    JobSourceMapping(
                        job_id=second_job_id,
                        source_id=source_id,
                        external_id="source-job-1",
                        source_url="https://example.test/1",
                    ),
                ]
            )
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

    asyncio.run(insert_duplicate_mapping())


def test_collection_run_counts_are_constrained(
    database_engine: AsyncEngine, clean_test_database: None
) -> None:
    source = JobSource(
        name="Count validation source",
        source_type="career_site",
        base_url="https://example.test",
    )
    source_id = save_records(database_engine, source)[0]

    async def insert_invalid_run() -> None:
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as session:
            session.add(
                CollectionRun(
                    source_id=source_id,
                    status="COMPLETED",
                    fetched_count=1,
                    accepted_count=2,
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

    asyncio.run(insert_invalid_run())


def test_foreign_key_delete_behavior(database_engine: AsyncEngine, clean_test_database: None) -> None:
    source = JobSource(
        name="Delete behavior source",
        source_type="career_site",
        base_url="https://example.test",
    )
    job = make_job()
    source_id, job_id = save_records(database_engine, source, job)
    save_records(
        database_engine,
        RawJob(source_id=source_id, external_id="raw-1", raw_payload={"title": job.title}),
        JobSourceMapping(
            job_id=job_id,
            source_id=source_id,
            external_id="mapped-1",
            source_url="https://example.test/jobs/1",
        ),
        CollectionRun(source_id=source_id, status="COMPLETED"),
        SavedJob(job_id=job_id),
        JobApplication(job_id=job_id, status=ApplicationStatus.APPLIED),
    )

    async def delete_source_and_job() -> tuple[int, int, object, int, int]:
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as session:
            await session.delete(await session.get(JobSource, source_id))
            await session.commit()
            raw_count = await session.scalar(select(func.count()).select_from(RawJob))
            mapping_count = await session.scalar(
                select(func.count()).select_from(JobSourceMapping)
            )
            run_source_id = await session.scalar(
                select(CollectionRun.source_id)
            )
            await session.delete(await session.get(Job, job_id))
            await session.commit()
            saved_count = await session.scalar(select(func.count()).select_from(SavedJob))
            application_count = await session.scalar(
                select(func.count()).select_from(JobApplication)
            )
            return raw_count, mapping_count, run_source_id, saved_count, application_count

    raw_count, mapping_count, run_source_id, saved_count, application_count = asyncio.run(
        delete_source_and_job()
    )
    assert raw_count == 0
    assert mapping_count == 0
    assert run_source_id is None
    assert saved_count == 0
    assert application_count == 0
