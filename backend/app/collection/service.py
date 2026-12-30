import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

import httpx
from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.automation.locks import PostgresAdvisoryLock
from app.collection.adapters.base import (
    AdapterSource,
    FetchBatch,
    SourceAdapterError,
)
from app.collection.adapters.registry import JobSourceRegistry
from app.collection.http import ReliableHTTPClient
from app.core.config import Settings
from app.models.catalog import CollectionRun, JobSource, RawJob
from app.schemas.collection import RawJobInput

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _FetchOutcome:
    batch: FetchBatch | None = None
    error_message: str | None = None
    retry_count: int = 0


class CollectionService:
    def __init__(
        self,
        session: AsyncSession,
        registry: JobSourceRegistry,
        settings: Settings,
    ) -> None:
        self._session = session
        self._registry = registry
        self._settings = settings

    async def collect(
        self,
        source_id: UUID | None = None,
        *,
        lock_already_held: bool = False,
    ) -> list[CollectionRun]:
        lock: PostgresAdvisoryLock | None = None
        if not lock_already_held:
            engine = self._engine()
            lock = PostgresAdvisoryLock(engine, "jobradar:collection-cycle")
            if not await lock.try_acquire():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A collection cycle is already running",
                )
        try:
            return await self._collect(source_id)
        finally:
            if lock is not None:
                await lock.release()

    async def _collect(self, source_id: UUID | None) -> list[CollectionRun]:
        sources = await self._load_sources(source_id)
        if not sources:
            return []

        runs, new_runs = await self._create_runs(sources, source_id)
        if not new_runs:
            return runs

        try:
            await self._fetch_and_complete(sources, new_runs)
        except asyncio.CancelledError:
            await asyncio.shield(self._mark_cancelled_runs(new_runs))
            raise
        return runs

    async def _fetch_and_complete(
        self, sources: list[JobSource], new_runs: list[CollectionRun]
    ) -> None:
        source_by_id = {source.id: self._adapter_source(source) for source in sources}
        run_by_source_id = {run.source_id: run for run in new_runs}
        timeout = httpx.Timeout(
            connect=self._settings.collection_connect_timeout_seconds,
            read=self._settings.collection_read_timeout_seconds,
            write=self._settings.collection_write_timeout_seconds,
            pool=self._settings.collection_pool_timeout_seconds,
        )
        limits = httpx.Limits(
            max_connections=self._settings.collection_max_concurrency,
            max_keepalive_connections=self._settings.collection_max_concurrency,
        )

        async with httpx.AsyncClient(
            timeout=timeout,
            limits=limits,
            follow_redirects=True,
        ) as client:
            async def fetch_one(current_source_id: UUID) -> tuple[UUID, _FetchOutcome]:
                source = source_by_id[current_source_id]
                run = run_by_source_id[current_source_id]
                http = ReliableHTTPClient(client, self._settings)
                try:
                    adapter = self._registry.resolve(current_source_id, source_by_id)
                    batch = await adapter.fetch(source, http)
                    if not isinstance(batch, FetchBatch):
                        raise SourceAdapterError("Adapter returned an invalid response")
                    return current_source_id, _FetchOutcome(
                        batch=batch, retry_count=http.retry_count
                    )
                except SourceAdapterError as error:
                    logger.warning(
                        "Job source fetch failed",
                        extra={
                            "source_id": str(current_source_id),
                            "run_id": str(run.id),
                            "error_type": type(error).__name__,
                        },
                    )
                    return current_source_id, _FetchOutcome(
                        error_message=str(error), retry_count=http.retry_count
                    )
                except Exception as error:
                    logger.error(
                        "Unexpected job source adapter failure",
                        extra={
                            "source_id": str(current_source_id),
                            "run_id": str(run.id),
                            "error_type": type(error).__name__,
                        },
                    )
                    return current_source_id, _FetchOutcome(
                        error_message=f"Adapter failed unexpectedly ({type(error).__name__})",
                        retry_count=http.retry_count,
                    )

            outcomes: list[tuple[UUID, _FetchOutcome]] = []
            source_ids = iter(run_by_source_id)

            async def worker() -> None:
                while True:
                    try:
                        current_source_id = next(source_ids)
                    except StopIteration:
                        return
                    outcomes.append(await fetch_one(current_source_id))

            worker_count = min(
                len(run_by_source_id), self._settings.collection_max_concurrency
            )
            await asyncio.gather(*(worker() for _ in range(worker_count)))

        outcome_by_source_id = dict(outcomes)
        for run in new_runs:
            await self._complete_run(run, outcome_by_source_id[run.source_id])

    async def _mark_cancelled_runs(self, runs: list[CollectionRun]) -> None:
        await self._session.rollback()
        now = datetime.now(timezone.utc)
        for run in runs:
            await self._session.refresh(run)
            if run.status != "RUNNING":
                continue
            run.status = "FAILED"
            run.completed_at = now
            run.failed_count = max(run.failed_count, 1)
            run.error_message = "Collection cancelled before completion"
            await self._update_source_health(run, succeeded=False, now=now)
        await self._session.commit()

    async def _load_sources(self, source_id: UUID | None) -> list[JobSource]:
        if source_id is not None:
            source = await self._session.get(JobSource, source_id)
            if source is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Source not found"
                )
            if not source.enabled:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail="Source is disabled"
                )
            return [source]

        return list(
            (
                await self._session.scalars(
                    select(JobSource)
                    .where(JobSource.enabled.is_(True))
                    .order_by(JobSource.id)
                )
            ).all()
        )

    async def _create_runs(
        self, sources: list[JobSource], requested_source_id: UUID | None
    ) -> tuple[list[CollectionRun], list[CollectionRun]]:
        runs: list[CollectionRun] = []
        new_runs: list[CollectionRun] = []
        for source in sources:
            run = CollectionRun(
                source_id=source.id,
                status="RUNNING",
                started_at=datetime.now(timezone.utc),
            )
            try:
                async with self._session.begin_nested():
                    self._session.add(run)
                    await self._session.flush()
                runs.append(run)
                new_runs.append(run)
            except IntegrityError as error:
                original = error.orig
                diagnostics = getattr(original, "diag", None)
                constraint_name = getattr(diagnostics, "constraint_name", None) or getattr(
                    original, "constraint_name", None
                )
                if constraint_name != "uq_collection_runs_active_source":
                    raise
                if requested_source_id is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="A collection run is already active for this source",
                    )
                active_run = await self._session.scalar(
                    select(CollectionRun)
                    .where(
                        CollectionRun.source_id == source.id,
                        CollectionRun.status == "RUNNING",
                    )
                    .order_by(CollectionRun.started_at.desc())
                    .limit(1)
                )
                if active_run is not None:
                    runs.append(active_run)

        await self._session.commit()
        return runs, new_runs

    async def _complete_run(self, run: CollectionRun, outcome: _FetchOutcome) -> None:
        now = datetime.now(timezone.utc)
        run.retry_count = outcome.retry_count
        if outcome.error_message is not None:
            run.status = "FAILED"
            run.failed_count = 1
            run.error_message = outcome.error_message
            run.completed_at = now
            await self._update_source_health(run, succeeded=False, now=now)
            await self._session.commit()
            logger.info(
                "Job source collection run completed",
                extra={
                    "run_id": str(run.id),
                    "source_id": str(run.source_id),
                    "status": run.status,
                    "fetched_count": run.fetched_count,
                    "accepted_count": run.accepted_count,
                    "duplicate_count": run.duplicate_count,
                    "failed_count": run.failed_count,
                },
            )
            return

        batch = outcome.batch
        if batch is None:
            raise RuntimeError("Successful collection outcome is missing its fetch batch")

        valid_records: list[RawJobInput] = []
        invalid_count = 0
        for candidate in batch.records:
            try:
                valid_records.append(
                    RawJobInput.model_validate(
                        {
                            "external_id": candidate.external_id,
                            "raw_payload": candidate.raw_payload,
                        }
                    )
                )
            except ValidationError:
                invalid_count += 1

        inserted_count = 0
        if valid_records:
            statement = (
                insert(RawJob)
                .values(
                    [
                        {
                            "source_id": run.source_id,
                            "external_id": record.external_id,
                            "raw_payload": record.raw_payload,
                        }
                        for record in valid_records
                    ]
                )
                .on_conflict_do_nothing(constraint="uq_raw_jobs_source_external_id")
                .returning(RawJob.id)
            )
            result = await self._session.execute(statement)
            inserted_count = len(result.scalars().all())

        run.fetched_count = batch.fetched_count
        run.accepted_count = inserted_count
        run.duplicate_count = len(valid_records) - inserted_count
        run.failed_count = invalid_count
        run.completed_at = now
        if invalid_count:
            run.status = (
                "PARTIAL"
                if inserted_count + run.duplicate_count > 0
                else "FAILED"
            )
            run.error_message = f"{invalid_count} record(s) failed validation"
        else:
            run.status = "SUCCEEDED"
            run.error_message = None
        await self._update_source_health(
            run, succeeded=run.status in {"SUCCEEDED", "PARTIAL"}, now=now
        )
        await self._session.commit()
        logger.info(
            "Job source collection run completed",
            extra={
                "run_id": str(run.id),
                "source_id": str(run.source_id),
                "status": run.status,
                "fetched_count": run.fetched_count,
                "accepted_count": run.accepted_count,
                "duplicate_count": run.duplicate_count,
                "failed_count": run.failed_count,
                "retry_count": run.retry_count,
            },
        )

    async def _update_source_health(
        self, run: CollectionRun, *, succeeded: bool, now: datetime
    ) -> None:
        if run.source_id is None:
            return
        source = await self._session.get(JobSource, run.source_id)
        if source is None:
            return
        source.last_execution_status = run.status
        if succeeded:
            source.last_successful_collection_at = now
            source.consecutive_failures = 0
            source.last_error = None
        else:
            source.last_failed_collection_at = now
            source.consecutive_failures += 1
            source.last_error = run.error_message

    def _engine(self) -> AsyncEngine:
        engine = self._session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError("CollectionService requires an async SQLAlchemy engine")
        return engine

    @staticmethod
    def _adapter_source(source: JobSource) -> AdapterSource:
        return AdapterSource(
            id=source.id,
            name=source.name,
            source_type=source.source_type,
            base_url=source.base_url,
            enabled=source.enabled,
            configuration=dict(source.configuration or {}),
        )
