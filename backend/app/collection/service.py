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
from sqlalchemy.ext.asyncio import AsyncSession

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

    async def collect(self, source_id: UUID | None = None) -> list[CollectionRun]:
        sources = await self._load_sources(source_id)
        if not sources:
            return []

        runs, new_runs = await self._create_runs(sources, source_id)
        if not new_runs:
            return runs

        source_by_id = {source.id: self._adapter_source(source) for source in sources}
        run_by_source_id = {run.source_id: run for run in new_runs}
        semaphore = asyncio.Semaphore(self._settings.collection_max_concurrency)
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
            http = ReliableHTTPClient(client, self._settings)

            async def fetch_one(current_source_id: UUID) -> tuple[UUID, _FetchOutcome]:
                source = source_by_id[current_source_id]
                run = run_by_source_id[current_source_id]
                async with semaphore:
                    try:
                        adapter = self._registry.resolve(current_source_id, source_by_id)
                        batch = await adapter.fetch(source, http)
                        if not isinstance(batch, FetchBatch):
                            raise SourceAdapterError("Adapter returned an invalid response")
                        return current_source_id, _FetchOutcome(batch=batch)
                    except SourceAdapterError as error:
                        logger.warning(
                            "Job source fetch failed",
                            extra={
                                "source_id": str(current_source_id),
                                "run_id": str(run.id),
                                "error_type": type(error).__name__,
                            },
                        )
                        return current_source_id, _FetchOutcome(error_message=str(error))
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
                            error_message=f"Adapter failed unexpectedly ({type(error).__name__})"
                        )

            outcomes = await asyncio.gather(
                *(fetch_one(source_id) for source_id in run_by_source_id)
            )

        outcome_by_source_id = dict(outcomes)
        for run in new_runs:
            await self._complete_run(run, outcome_by_source_id[run.source_id])
        return runs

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
        if outcome.error_message is not None:
            run.status = "FAILED"
            run.failed_count = 1
            run.error_message = outcome.error_message
            run.completed_at = now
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
