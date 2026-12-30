import asyncio
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.api.routes.collection import get_job_source_registry
from app.collection.adapters.base import (
    AdapterSource,
    FetchBatch,
    JobSourceAdapter,
    RawRecordCandidate,
    SourceResponseError,
)
from app.collection.adapters.registry import JobSourceRegistry
from app.collection.http import ReliableHTTPClient
from app.collection.service import CollectionService
from app.core.config import Settings
from app.models.catalog import CollectionRun, JobSource, RawJob
from tests.helpers import save_records


class StubJSONAdapter(JobSourceAdapter):
    source_type = "json_api"

    def __init__(
        self,
        records: list[RawRecordCandidate] | None = None,
        failing_source_ids: set[UUID] | None = None,
    ) -> None:
        self.records = records or [
            RawRecordCandidate(
                external_id="external-1",
                raw_payload={"title": "Backend Engineer"},
            )
        ]
        self.failing_source_ids = failing_source_ids or set()

    async def fetch(
        self, source: AdapterSource, http: ReliableHTTPClient
    ) -> FetchBatch:
        if source.id in self.failing_source_ids:
            raise SourceResponseError("Mock source failure")
        return FetchBatch(records=self.records)


class ConcurrencyAdapter(StubJSONAdapter):
    def __init__(self) -> None:
        super().__init__(records=[])
        self.active = 0
        self.maximum_active = 0

    async def fetch(
        self, source: AdapterSource, http: ReliableHTTPClient
    ) -> FetchBatch:
        self.active += 1
        self.maximum_active = max(self.maximum_active, self.active)
        try:
            await asyncio.sleep(0.02)
            return FetchBatch(records=[])
        finally:
            self.active -= 1


def _add_source(
    engine: AsyncEngine,
    *,
    name: str = "Configured source",
    source_type: str = "json_api",
    enabled: bool = True,
    configuration: dict | None = None,
    base_url: str = "https://example.org/jobs",
) -> UUID:
    source = JobSource(
        name=name,
        source_type=source_type,
        base_url=base_url,
        enabled=enabled,
        configuration=configuration or {},
    )
    return save_records(engine, source)[0]


def _install_registry(api_client: TestClient, adapter: JobSourceAdapter) -> None:
    api_client.app.dependency_overrides[get_job_source_registry] = lambda: (
        JobSourceRegistry((adapter,))
    )


def test_collection_persists_records_counts_duplicates_and_invalid_items(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    source_id = _add_source(database_engine)
    _install_registry(
        api_client,
        StubJSONAdapter(
            records=[
                RawRecordCandidate(
                    external_id="same-id", raw_payload={"title": "First"}
                ),
                RawRecordCandidate(
                    external_id="same-id", raw_payload={"title": "Duplicate"}
                ),
                RawRecordCandidate(external_id=None, raw_payload="not an object"),
            ]
        ),
    )

    response = api_client.post(
        "/api/collection/trigger", json={"source_id": str(source_id)}
    )
    assert response.status_code == 200
    run = response.json()["runs"][0]
    assert run["source_id"] == str(source_id)
    assert run["status"] == "PARTIAL"
    assert run["fetched_count"] == 3
    assert run["accepted_count"] == 1
    assert run["duplicate_count"] == 1
    assert run["failed_count"] == 1
    assert run["retry_count"] == 0

    async def read_persisted() -> tuple[int, dict]:
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as session:
            raw_job = await session.scalar(select(RawJob))
            count = await session.scalar(select(func.count()).select_from(RawJob))
            return count or 0, raw_job.raw_payload

    count, payload = asyncio.run(read_persisted())
    assert count == 1
    assert payload == {"title": "First"}

    detail = api_client.get(f"/api/collection/runs/{run['id']}")
    assert detail.status_code == 200
    assert detail.json()["duplicate_count"] == 1
    assert api_client.get(f"/api/collection/runs/{uuid4()}").status_code == 404
    assert api_client.get("/api/collection/runs/not-a-uuid").status_code == 422


def test_collection_continues_after_a_source_failure(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    failed_id = _add_source(database_engine, name="Failing source")
    successful_id = _add_source(database_engine, name="Successful source")
    _install_registry(
        api_client,
        StubJSONAdapter(failing_source_ids={failed_id}),
    )

    response = api_client.post("/api/collection/trigger")
    assert response.status_code == 200
    runs_by_source = {
        UUID(run["source_id"]): run for run in response.json()["runs"]
    }
    assert runs_by_source[failed_id]["status"] == "FAILED"
    assert runs_by_source[failed_id]["failed_count"] == 1
    assert runs_by_source[successful_id]["status"] == "SUCCEEDED"
    assert runs_by_source[successful_id]["accepted_count"] == 1

    async def count_raw_jobs() -> int:
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as session:
            return await session.scalar(select(func.count()).select_from(RawJob)) or 0

    assert asyncio.run(count_raw_jobs()) == 1


def test_collection_creates_only_bounded_worker_tasks(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    for index in range(8):
        _add_source(database_engine, name=f"Bounded source {index}")
    adapter = ConcurrencyAdapter()

    async def collect():
        session_factory = async_sessionmaker(database_engine, expire_on_commit=False)
        async with session_factory() as session:
            return await CollectionService(
                session,
                JobSourceRegistry((adapter,)),
                Settings(collection_max_concurrency=2),
            ).collect()

    runs = asyncio.run(collect())
    assert len(runs) == 8
    assert adapter.maximum_active == 2


def test_disabled_unknown_and_overlapping_sources_are_handled(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    disabled_id = _add_source(database_engine, name="Disabled", enabled=False)
    disabled_response = api_client.post(
        "/api/collection/trigger", json={"source_id": str(disabled_id)}
    )
    assert disabled_response.status_code == 409

    unsupported_id = _add_source(
        database_engine, name="Unsupported", source_type="unsupported_type"
    )
    _install_registry(api_client, StubJSONAdapter())
    unsupported_response = api_client.post(
        "/api/collection/trigger", json={"source_id": str(unsupported_id)}
    )
    assert unsupported_response.status_code == 200
    assert unsupported_response.json()["runs"][0]["status"] == "FAILED"

    source_id = _add_source(database_engine, name="Already running")
    save_records(
        database_engine,
        CollectionRun(source_id=source_id, status="RUNNING"),
    )
    overlap = api_client.post(
        "/api/collection/trigger", json={"source_id": str(source_id)}
    )
    assert overlap.status_code == 409
    assert api_client.post(
        "/api/collection/trigger", json={"source_id": "not-a-uuid"}
    ).status_code == 422
    assert api_client.post(
        "/api/collection/trigger", json={"unexpected": True}
    ).status_code == 422


def test_source_health_redacts_credentials_and_reports_latest_run(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    source_id = _add_source(
        database_engine,
        configuration={
            "headers": {"X-Partner-Credential": "secret-value"},
            "header_env": {"Authorization": "PARTNER_TOKEN"},
        },
        base_url="https://example.org/jobs?token=url-secret#private",
    )
    run_id = save_records(
        database_engine,
        CollectionRun(
            source_id=source_id,
            status="FAILED",
            failed_count=1,
            error_message="Configured source failed",
        ),
    )[0]

    response = api_client.get("/api/sources")
    assert response.status_code == 200
    source = response.json()[0]
    assert source["base_url"] == "https://example.org/jobs?token=REDACTED"
    assert source["configuration"]["headers"]["X-Partner-Credential"] == "REDACTED"
    assert source["configuration"]["header_env"]["Authorization"] == "PARTNER_TOKEN"
    assert source["last_run_status"] == "FAILED"
    assert source["last_error"] == "Configured source failed"
    assert source["currently_running"] is False
    assert "secret-value" not in response.text
    assert "url-secret" not in response.text
    assert api_client.get(f"/api/collection/runs/{run_id}").status_code == 200
