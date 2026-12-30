import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from apscheduler.schedulers.base import STATE_PAUSED
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.api.routes.automation import get_automation_runtime
from app.automation.locks import PostgresAdvisoryLock
from app.automation.scheduler import AutomationRuntime
from app.automation.service import AutomationService
from app.collection.adapters.base import (
    AdapterSource,
    FetchBatch,
    JobSourceAdapter,
    RawRecordCandidate,
    SourceResponseError,
)
from app.collection.adapters.registry import JobSourceRegistry
from app.core.config import Settings
from app.models.automation import AutomationExecution
from app.models.catalog import CollectionRun, JobSource, RawJob
from app.models.processing import ProcessingRun
from tests.helpers import save_records


class StubAdapter(JobSourceAdapter):
    source_type = "json_api"

    async def fetch(self, source: AdapterSource, http) -> FetchBatch:
        return FetchBatch(
            records=[
                RawRecordCandidate(
                    external_id="scheduled-job",
                    raw_payload={
                        "title": "Java Developer",
                        "company": "Example Company",
                        "location": "Remote",
                        "description": "Fresher role using Spring Boot and PostgreSQL",
                        "skills": ["Java", "Spring Boot", "PostgreSQL"],
                    },
                )
            ]
        )


class FailingAdapter(StubAdapter):
    async def fetch(self, source: AdapterSource, http) -> FetchBatch:
        raise SourceResponseError("Temporary source outage")


class BlockingAdapter(StubAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()

    async def fetch(self, source: AdapterSource, http) -> FetchBatch:
        self.started.set()
        await asyncio.Event().wait()


def _add_source(engine: AsyncEngine, name: str = "Automation source") -> UUID:
    return save_records(
        engine,
        JobSource(
            name=name,
            source_type="json_api",
            base_url="https://source.example/jobs",
        ),
    )[0]


def _override_runtime(
    api_client: TestClient, database_engine: AsyncEngine
) -> AutomationRuntime:
    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
    runtime = AutomationRuntime(
        database_engine,
        session_factory,
        Settings(automation_enabled=False),
        registry_factory=lambda: JobSourceRegistry((StubAdapter(),)),
    )
    api_client.app.dependency_overrides[get_automation_runtime] = lambda: runtime
    return runtime


def test_manual_collection_runs_processing_and_tracks_source_health(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    source_id = _add_source(database_engine)
    runtime = _override_runtime(api_client, database_engine)

    response = api_client.post("/api/automation/trigger")

    assert response.status_code == 200
    result = response.json()
    assert result["collection"]["status"] == "COMPLETED"
    assert result["collection"]["source_id"] is None
    assert result["collection"]["fetched_count"] == 1
    assert result["collection"]["accepted_count"] == 1
    assert result["processing"]["status"] == "COMPLETED"
    assert result["processing"]["processed_count"] == 1

    health = api_client.get("/api/sources/health")
    assert health.status_code == 200
    source = next(item for item in health.json() if item["id"] == str(source_id))
    assert source["last_execution_status"] == "SUCCEEDED"
    assert source["last_successful_collection_at"] is not None
    assert source["consecutive_failures"] == 0
    assert source["last_error"] is None

    history = api_client.get("/api/automation/history?page=1&page_size=10")
    assert history.status_code == 200
    assert history.json()["total"] == 2
    assert {item["execution_type"] for item in history.json()["items"]} == {
        "COLLECTION",
        "PROCESSING",
    }
    assert runtime.scheduler_running is False
    api_client.app.dependency_overrides.pop(get_automation_runtime, None)


def test_automation_pause_resume_status_and_request_validation(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    _override_runtime(api_client, database_engine)

    status_response = api_client.get("/api/automation/status")
    assert status_response.status_code == 200
    assert status_response.json()["automation_enabled"] is False
    assert status_response.json()["schedules"]["collection"] == "every 2 hour(s)"
    assert status_response.json()["schedules"]["source_health"] == "every 6 hour(s)"

    paused = api_client.post("/api/automation/pause")
    assert paused.status_code == 200
    assert paused.json()["paused"] is True
    assert api_client.get("/api/automation/status").json()["paused"] is True

    resumed = api_client.post("/api/automation/resume")
    assert resumed.status_code == 200
    assert resumed.json()["paused"] is False
    assert api_client.post(
        "/api/automation/trigger",
        json={"execution_type": "PROCESSING", "source_id": str(uuid4())},
    ).status_code == 422
    assert api_client.get("/api/automation/history?page=0").status_code == 422
    api_client.app.dependency_overrides.pop(get_automation_runtime, None)


def test_manual_source_failure_updates_health_without_processing(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    source_id = _add_source(database_engine, "Failing automation source")
    runtime = _override_runtime(api_client, database_engine)
    runtime.service._registry_factory = lambda: JobSourceRegistry((FailingAdapter(),))

    response = api_client.post(
        "/api/automation/trigger",
        json={"execution_type": "COLLECTION", "source_id": str(source_id)},
    )

    assert response.status_code == 200
    assert response.json()["collection"]["status"] == "FAILED"
    assert response.json()["collection"]["source_id"] == str(source_id)
    assert response.json()["processing"] is None
    health = api_client.get("/api/sources/health").json()[0]
    assert health["last_execution_status"] == "FAILED"
    assert health["last_failed_collection_at"] is not None
    assert health["consecutive_failures"] == 1
    assert health["last_error"] == "Temporary source outage"
    api_client.app.dependency_overrides.pop(get_automation_runtime, None)


def test_scheduled_collection_callback_processes_new_records(
    database_engine: AsyncEngine, clean_test_database: None
) -> None:
    _add_source(database_engine, "Scheduled callback source")
    runtime = AutomationRuntime(
        database_engine,
        async_sessionmaker(database_engine, expire_on_commit=False),
        Settings(automation_enabled=False),
        registry_factory=lambda: JobSourceRegistry((StubAdapter(),)),
    )

    asyncio.run(runtime._run_collection())

    async def read_runs():
        async with async_sessionmaker(
            database_engine, expire_on_commit=False
        )() as session:
            return list(
                (
                    await session.scalars(
                        select(AutomationExecution).order_by(
                            AutomationExecution.execution_type
                        )
                    )
                ).all()
            )

    executions = asyncio.run(read_runs())
    assert {execution.execution_type for execution in executions} == {
        "COLLECTION",
        "PROCESSING",
    }
    assert all(execution.status == "COMPLETED" for execution in executions)


def test_manual_trigger_rejects_an_existing_database_lock(
    database_engine: AsyncEngine,
) -> None:
    service = AutomationService(
        database_engine,
        async_sessionmaker(database_engine, expire_on_commit=False),
        Settings(automation_enabled=False),
    )

    async def verify_conflict() -> None:
        lock = PostgresAdvisoryLock(database_engine, "jobradar:collection-cycle")
        assert await lock.try_acquire()
        try:
            with pytest.raises(HTTPException) as error:
                await service.trigger("COLLECTION")
            assert error.value.status_code == 409
        finally:
            await lock.release()

    asyncio.run(verify_conflict())


def test_source_health_and_history_cleanup_are_tracked(
    database_engine: AsyncEngine, clean_test_database: None
) -> None:
    source_id = _add_source(database_engine, "Health summary source")
    old_time = datetime.now(timezone.utc) - timedelta(days=60)
    old_execution_id = save_records(
        database_engine,
        AutomationExecution(
            execution_type="COLLECTION",
            status="COMPLETED",
            started_at=old_time,
            completed_at=old_time,
        ),
    )[0]
    save_records(
        database_engine,
        CollectionRun(
            source_id=source_id,
            status="SUCCEEDED",
            started_at=old_time,
            completed_at=old_time,
        ),
    )

    async def mark_source_unhealthy():
        async with async_sessionmaker(
            database_engine, expire_on_commit=False
        )() as session:
            source = await session.get(JobSource, source_id)
            source.consecutive_failures = 1
            source.last_execution_status = "FAILED"
            await session.commit()

    asyncio.run(mark_source_unhealthy())
    service = AutomationService(
        database_engine,
        async_sessionmaker(database_engine, expire_on_commit=False),
        Settings(automation_execution_retention_days=30),
    )

    health_run = asyncio.run(service.run_source_health_check())
    cleanup_run = asyncio.run(service.cleanup_history())

    async def read_retained():
        async with async_sessionmaker(
            database_engine, expire_on_commit=False
        )() as session:
            return (
                await session.get(AutomationExecution, old_execution_id),
                await session.scalar(select(CollectionRun)),
            )

    old_execution, collection_run = asyncio.run(read_retained())
    assert health_run.status == "PARTIALLY_COMPLETED"
    assert health_run.failed_count == 1
    assert cleanup_run.processed_count == 1
    assert old_execution is None
    assert collection_run is not None


def test_scheduler_configuration_duplicate_start_pause_resume_and_shutdown(
    database_engine: AsyncEngine, clean_test_database: None
) -> None:
    runtime = AutomationRuntime(
        database_engine,
        async_sessionmaker(database_engine, expire_on_commit=False),
        Settings(
            automation_enabled=True,
            collection_interval_hours=3,
            source_health_interval_hours=7,
            automation_cleanup_interval_hours=12,
        ),
    )

    async def lifecycle() -> None:
        assert runtime.start() is True
        assert runtime.start() is False
        assert runtime._scheduler.get_job("jobradar-collection").trigger.interval.total_seconds() == 3 * 3600
        assert runtime._scheduler.get_job("jobradar-source-health").trigger.interval.total_seconds() == 7 * 3600
        await runtime.pause()
        assert runtime._scheduler.state == STATE_PAUSED
        await runtime.resume()
        assert runtime._scheduler.state != STATE_PAUSED
        await runtime.shutdown()
        assert runtime.scheduler_running is False

    asyncio.run(lifecycle())


def test_fastapi_lifespan_starts_and_stops_the_configured_scheduler(
    database_engine: AsyncEngine, clean_test_database: None, monkeypatch
) -> None:
    import app.main as main_module

    previous_settings = main_module.settings
    monkeypatch.setattr(
        main_module,
        "settings",
        Settings(automation_enabled=True, collection_interval_hours=4),
    )

    async def lifecycle() -> None:
        async with main_module.lifespan(main_module.app):
            runtime = main_module.app.state.automation_runtime
            assert runtime.scheduler_running is True
            assert (
                runtime._scheduler.get_job("jobradar-collection")
                .trigger.interval.total_seconds()
                == 4 * 3600
            )
        assert runtime.scheduler_running is False

    try:
        asyncio.run(lifecycle())
    finally:
        monkeypatch.setattr(main_module, "settings", previous_settings)


def test_shutdown_cancels_collection_and_records_failed_status(
    database_engine: AsyncEngine, clean_test_database: None
) -> None:
    source_id = _add_source(database_engine, "Cancelled source")
    adapter = BlockingAdapter()
    runtime = AutomationRuntime(
        database_engine,
        async_sessionmaker(database_engine, expire_on_commit=False),
        Settings(
            automation_enabled=True,
            automation_shutdown_timeout_seconds=0.01,
        ),
        registry_factory=lambda: JobSourceRegistry((adapter,)),
    )

    async def shutdown_active_collection() -> None:
        runtime.start()
        runtime._scheduler.pause()
        runtime._scheduler.remove_job("jobradar-startup-recovery")
        runtime._scheduler.resume()
        await asyncio.sleep(0)
        task = asyncio.create_task(runtime._run_collection())
        await asyncio.wait_for(adapter.started.wait(), timeout=5)
        await runtime.shutdown()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(shutdown_active_collection())

    async def read_failed_state():
        async with async_sessionmaker(
            database_engine, expire_on_commit=False
        )() as session:
            execution = await session.scalar(
                select(AutomationExecution).where(
                    AutomationExecution.execution_type == "COLLECTION"
                )
            )
            run = await session.scalar(
                select(CollectionRun).where(CollectionRun.source_id == source_id)
            )
            return execution, run

    execution, run = asyncio.run(read_failed_state())
    assert execution.status == "FAILED"
    assert run.status == "FAILED"
    assert run.completed_at is not None


def test_startup_recovery_marks_abandoned_runs_and_resumes_pending_jobs(
    database_engine: AsyncEngine, clean_test_database: None
) -> None:
    source_id = _add_source(database_engine, "Recovery source")
    raw_id = save_records(
        database_engine,
        RawJob(
            source_id=source_id,
            external_id="recovery-job",
            raw_payload={
                "title": "Java Developer",
                "company": "Example Company",
                "location": "Remote",
                "description": "Fresher role using Spring Boot",
            },
            processing_status="PROCESSING",
        ),
    )[0]
    collection_id, processing_id = save_records(
        database_engine,
        AutomationExecution(execution_type="COLLECTION", status="RUNNING"),
        AutomationExecution(execution_type="PROCESSING", status="RUNNING"),
    )
    collection_run_id = save_records(
        database_engine, CollectionRun(source_id=source_id, status="RUNNING")
    )[0]
    processing_run_id = save_records(
        database_engine, ProcessingRun(status="RUNNING")
    )[0]
    service = AutomationService(
        database_engine,
        async_sessionmaker(database_engine, expire_on_commit=False),
        Settings(automation_enabled=False),
    )

    asyncio.run(service.recover_and_resume())

    async def read_state():
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as session:
            return (
                await session.get(AutomationExecution, collection_id),
                await session.get(AutomationExecution, processing_id),
                await session.get(CollectionRun, collection_run_id),
                await session.get(ProcessingRun, processing_run_id),
                await session.get(RawJob, raw_id),
                await session.get(JobSource, source_id),
            )

    recovered = asyncio.run(read_state())
    assert recovered[0].status == "FAILED"
    assert recovered[1].status == "FAILED"
    assert recovered[2].status == "FAILED"
    assert recovered[3].status == "FAILED"
    assert recovered[4].processing_status == "PROCESSED"
    assert recovered[5].last_execution_status == "FAILED"
    assert recovered[5].consecutive_failures == 1
