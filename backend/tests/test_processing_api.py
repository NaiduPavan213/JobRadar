import asyncio
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.models.catalog import JobSource, RawJob
from app.models.jobs import Job, JobSourceMapping
from app.models.processing import JobDuplicateCandidate, ProcessingRun
from app.processing.service import ProcessingService
from app.core.config import Settings
from tests.helpers import make_job, save_records


def _add_source(engine: AsyncEngine, name: str | None = None) -> UUID:
    name = name or f"Processing test source {uuid4()}"
    return save_records(
        engine,
        JobSource(
            name=name,
            source_type="json_api",
            base_url="https://source.example/jobs",
        ),
    )[0]


def _add_raw_job(
    engine: AsyncEngine,
    source_id: UUID,
    payload: dict,
    external_id: str | None = None,
) -> UUID:
    return save_records(
        engine,
        RawJob(
            source_id=source_id,
            external_id=external_id,
            raw_payload=payload,
        ),
    )[0]


def _payload(**overrides) -> dict:
    payload = {
        "title": "Java Developer",
        "company": "Northstar Labs",
        "location": "Bengaluru, India",
        "work_mode": "remote",
        "employment_type": "full-time",
        "description": "Fresher role building Spring Boot APIs.",
        "skills": ["Java", "Spring Boot", "PostgreSQL"],
        "application_url": "https://jobs.example/apply?id=java-1&utm_source=rss",
        "posted_at": "2026-12-29T12:00:00Z",
    }
    payload.update(overrides)
    return payload


def _read_count(engine: AsyncEngine, model) -> int:
    async def count() -> int:
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session:
            return await session.scalar(select(func.count()).select_from(model)) or 0

    return asyncio.run(count())


def test_processing_trigger_persists_normalized_scored_job_and_run_statistics(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    source_id = _add_source(database_engine)
    raw_id = _add_raw_job(database_engine, source_id, _payload(), "java-1")

    response = api_client.post("/api/processing/trigger", json={"batch_size": 10})
    assert response.status_code == 200
    run = response.json()
    assert run["status"] == "COMPLETED"
    assert run["fetched_count"] == 1
    assert run["processed_count"] == 1
    assert run["duplicate_count"] == run["failed_count"] == run["skipped_count"] == 0

    async def read_processed():
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as session:
            raw = await session.get(RawJob, raw_id)
            job = await session.scalar(select(Job))
            mapping = await session.scalar(select(JobSourceMapping))
            return raw, job, mapping

    raw, job, mapping = asyncio.run(read_processed())
    assert raw.processing_status == "PROCESSED"
    assert raw.processing_attempts == 1
    assert raw.processing_error is None
    assert job.title == "Java Developer"
    assert job.normalized_company == "northstar labs"
    assert job.primary_category == "JAVA_BACKEND"
    assert job.experience_category == "FRESHER"
    assert job.skills == ["Spring Boot", "PostgreSQL", "Java"]
    assert 0 <= job.relevance_score <= 100
    assert sum(job.score_breakdown.values()) == job.relevance_score
    assert job.score_reasons
    assert job.canonical_url == "https://jobs.example/apply?id=java-1"
    assert mapping.source_id == source_id
    assert mapping.external_id == "java-1"
    assert api_client.get(f"/api/processing/runs/{run['id']}").status_code == 200
    listing = api_client.get("/api/processing/runs?page=1&page_size=1")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    again = api_client.post("/api/processing/trigger")
    assert again.status_code == 200
    assert again.json()["fetched_count"] == 0
    assert _read_count(database_engine, Job) == 1


def test_malformed_record_does_not_abort_batch_and_failures_are_bounded(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    source_id = _add_source(database_engine)
    invalid_id = _add_raw_job(
        database_engine,
        source_id,
        _payload(company=None),
        "invalid",
    )
    _add_raw_job(database_engine, source_id, _payload(), "valid")

    response = api_client.post("/api/processing/trigger")
    assert response.status_code == 200
    run = response.json()
    assert run["status"] == "PARTIAL"
    assert run["fetched_count"] == 2
    assert run["processed_count"] == 1
    assert run["failed_count"] == 1

    async def read_invalid():
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as session:
            return await session.get(RawJob, invalid_id)

    invalid = asyncio.run(read_invalid())
    assert invalid.processing_status == "FAILED"
    assert invalid.processing_attempts == 1
    assert "company" in invalid.processing_error

    for attempt in (2, 3):
        repeated = api_client.post("/api/processing/trigger")
        assert repeated.status_code == 200
        assert repeated.json()["failed_count"] == 1
        assert repeated.json()["fetched_count"] == 1
        assert repeated.json()["retry_count"] == attempt - 1
    exhausted = api_client.post("/api/processing/trigger")
    assert exhausted.status_code == 200
    assert exhausted.json()["fetched_count"] == 0

    invalid = asyncio.run(read_invalid())
    assert invalid.processing_attempts == 3


def test_deduplication_attaches_mappings_and_keeps_fuzzy_matches_separate(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    source_id = _add_source(database_engine)
    existing_job = make_job(
        title="Java Developer",
        company="Northstar Labs",
        location="Bengaluru, India",
        canonical_url="https://jobs.example/apply?id=java-1",
    )
    existing_id = save_records(database_engine, existing_job)[0]
    save_records(
        database_engine,
        JobSourceMapping(
            job_id=existing_id,
            source_id=source_id,
            external_id="known-id",
            source_url="https://jobs.example/apply?id=java-1",
        ),
    )
    _add_raw_job(database_engine, source_id, _payload(), "known-id")
    _add_raw_job(
        database_engine,
        source_id,
        _payload(
            application_url="https://jobs.example/apply?id=java-1&utm_medium=feed"
        ),
        "another-id",
    )

    response = api_client.post("/api/processing/trigger")
    assert response.status_code == 200
    assert response.json()["duplicate_count"] == 2
    assert response.json()["processed_count"] == 0
    assert _read_count(database_engine, Job) == 1
    assert _read_count(database_engine, JobSourceMapping) == 1

    _add_raw_job(
        database_engine,
        source_id,
        _payload(
            title="Java Developer",
            company="Northstar Labs Limited",
            application_url="https://jobs.example/apply?id=similar-but-distinct",
        ),
        "fuzzy-id",
    )
    fuzzy_response = api_client.post("/api/processing/trigger")
    assert fuzzy_response.status_code == 200
    assert fuzzy_response.json()["processed_count"] == 1
    assert fuzzy_response.json()["duplicate_count"] == 0
    assert _read_count(database_engine, Job) == 2
    assert _read_count(database_engine, JobDuplicateCandidate) >= 1


def test_batch_limit_reports_skipped_records_and_processing_ids_validate(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    source_id = _add_source(database_engine)
    for index in range(3):
        _add_raw_job(database_engine, source_id, _payload(), f"batch-{index}")

    response = api_client.post(
        "/api/processing/trigger", json={"batch_size": 1}
    )
    assert response.status_code == 200
    assert response.json()["fetched_count"] == 1
    assert response.json()["skipped_count"] == 2
    assert api_client.get(f"/api/processing/runs/{uuid4()}").status_code == 404
    assert api_client.get("/api/processing/runs/not-a-uuid").status_code == 422
    assert api_client.post(
        "/api/processing/trigger", json={"batch_size": 0}
    ).status_code == 422


def test_database_record_failure_is_isolated_from_other_records(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    source_id = _add_source(database_engine)
    invalid_id = _add_raw_job(
        database_engine,
        source_id,
        _payload(company="C" * 301),
        "too-long-company",
    )
    _add_raw_job(database_engine, source_id, _payload(), "database-good")

    response = api_client.post("/api/processing/trigger")
    assert response.status_code == 200
    assert response.json()["status"] == "PARTIAL"
    assert response.json()["processed_count"] == 1
    assert response.json()["failed_count"] == 1
    assert _read_count(database_engine, Job) == 1

    async def read_failed():
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as session:
            return await session.get(RawJob, invalid_id)

    failed = asyncio.run(read_failed())
    assert failed.processing_status == "FAILED"
    assert failed.processing_error.startswith("Record processing failed (")


def test_concurrent_processor_skips_rows_locked_by_another_transaction(
    database_engine: AsyncEngine, clean_test_database: None
) -> None:
    source_id = _add_source(database_engine)
    raw_id = _add_raw_job(database_engine, source_id, _payload(), "locked")

    async def check_locking():
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as locking_session:
            await locking_session.begin()
            locked = await locking_session.scalar(
                select(RawJob)
                .where(RawJob.id == raw_id)
                .with_for_update()
            )
            assert locked is not None
            async with session_factory() as processing_session:
                run = await ProcessingService(
                    processing_session, Settings()
                ).process_pending()
                assert run.fetched_count == 0
                assert run.skipped_count == 1
            await locking_session.rollback()

    asyncio.run(check_locking())