import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.automation.locks import PostgresAdvisoryLock
from app.collection.adapters.json_api import JSONAPIAdapter
from app.collection.adapters.registry import JobSourceRegistry
from app.collection.adapters.rss import RSSAtomAdapter
from app.collection.service import CollectionService
from app.core.config import Settings
from app.models.automation import AutomationExecution, AutomationState
from app.models.catalog import CollectionRun, JobSource, RawJob
from app.models.processing import ProcessingRun
from app.processing.service import ProcessingService

logger = logging.getLogger(__name__)

_LOCK_NAMES = {
    "COLLECTION": "jobradar:collection-cycle",
    "PROCESSING": "jobradar:processing-cycle",
    "SOURCE_HEALTH": "jobradar:source-health",
    "CLEANUP": "jobradar:execution-cleanup",
}


@dataclass(frozen=True, slots=True)
class AutomationTriggerResult:
    collection: AutomationExecution | None = None
    processing: AutomationExecution | None = None


class AutomationService:
    def __init__(
        self,
        engine: AsyncEngine,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        registry_factory: Callable[[], JobSourceRegistry] | None = None,
    ) -> None:
        self._engine = engine
        self._session_factory = session_factory
        self._settings = settings
        self._registry_factory = registry_factory or _default_registry

    async def trigger(
        self,
        execution_type: str = "COLLECTION",
        source_id: UUID | None = None,
    ) -> AutomationTriggerResult:
        if execution_type == "PROCESSING":
            return AutomationTriggerResult(processing=await self.run_processing())
        if execution_type != "COLLECTION":
            raise ValueError(f"Unsupported manual automation type: {execution_type}")

        collection = await self.run_collection(source_id)
        processing = None
        if collection.status in {"COMPLETED", "PARTIALLY_COMPLETED"}:
            processing = await self.run_processing()
        return AutomationTriggerResult(collection=collection, processing=processing)

    async def run_collection(
        self, source_id: UUID | None = None
    ) -> AutomationExecution:
        lock, execution_id = await self._start_locked_execution(
            "COLLECTION", source_id
        )
        try:
            async with self._session_factory() as session:
                runs = await CollectionService(
                    session, self._registry_factory(), self._settings
                ).collect(source_id, lock_already_held=True)
                fetched = sum(run.fetched_count for run in runs)
                accepted = sum(run.accepted_count for run in runs)
                duplicates = sum(run.duplicate_count for run in runs)
                failed = sum(run.failed_count for run in runs)
                retries = sum(run.retry_count for run in runs)
                statuses = {run.status for run in runs}
            if not runs:
                run_status = "COMPLETED"
            elif statuses == {"FAILED"}:
                run_status = "FAILED"
            elif statuses.intersection({"FAILED", "PARTIAL", "RUNNING"}):
                run_status = "PARTIALLY_COMPLETED"
            else:
                run_status = "COMPLETED"
            await self._finish_execution(
                execution_id,
                status_value=run_status,
                fetched_count=fetched,
                accepted_count=accepted,
                duplicate_count=duplicates,
                failed_count=failed,
                retry_count=retries,
                error_details=(
                    f"{failed} record(s) failed collection"
                    if failed
                    else None
                ),
            )
        except asyncio.CancelledError:
            await asyncio.shield(
                self._finish_execution(
                    execution_id,
                    status_value="FAILED",
                    error_details="Collection was cancelled during shutdown",
                )
            )
            raise
        except Exception as error:
            await self._finish_execution(
                execution_id,
                status_value="FAILED",
                failed_count=1,
                error_details=_error_details(error),
            )
            raise
        finally:
            await lock.release()
        return await self._get_execution(execution_id)

    async def run_processing(self) -> AutomationExecution:
        lock, execution_id = await self._start_locked_execution("PROCESSING")
        try:
            async with self._session_factory() as session:
                run = await ProcessingService(session, self._settings).process_pending(
                    lock_already_held=True
                )
                status_value = {
                    "COMPLETED": "COMPLETED",
                    "PARTIAL": "PARTIALLY_COMPLETED",
                    "FAILED": "FAILED",
                }.get(run.status, "FAILED")
                values = {
                    "status_value": status_value,
                    "fetched_count": run.fetched_count,
                    "processed_count": run.processed_count,
                    "duplicate_count": run.duplicate_count,
                    "failed_count": run.failed_count,
                    "retry_count": run.retry_count,
                    "error_details": run.error_message,
                }
            await self._finish_execution(execution_id, **values)
        except asyncio.CancelledError:
            await asyncio.shield(
                self._finish_execution(
                    execution_id,
                    status_value="FAILED",
                    error_details="Processing was cancelled during shutdown",
                )
            )
            raise
        except Exception as error:
            await self._finish_execution(
                execution_id,
                status_value="FAILED",
                failed_count=1,
                error_details=_error_details(error),
            )
            raise
        finally:
            await lock.release()
        return await self._get_execution(execution_id)

    async def run_source_health_check(self) -> AutomationExecution:
        lock, execution_id = await self._start_locked_execution("SOURCE_HEALTH")
        try:
            async with self._session_factory() as session:
                sources = list((await session.scalars(select(JobSource))).all())
                enabled_sources = [source for source in sources if source.enabled]
                failed_sources = [
                    source
                    for source in enabled_sources
                    if source.consecutive_failures > 0
                ]
            await self._finish_execution(
                execution_id,
                status_value=(
                    "PARTIALLY_COMPLETED" if failed_sources else "COMPLETED"
                ),
                fetched_count=len(sources),
                processed_count=len(enabled_sources),
                failed_count=len(failed_sources),
                error_details=(
                    f"{len(failed_sources)} enabled source(s) have recent failures"
                    if failed_sources
                    else None
                ),
            )
        except asyncio.CancelledError:
            await asyncio.shield(
                self._finish_execution(
                    execution_id,
                    status_value="FAILED",
                    error_details="Source health check was cancelled during shutdown",
                )
            )
            raise
        except Exception as error:
            await self._finish_execution(
                execution_id,
                status_value="FAILED",
                failed_count=1,
                error_details=_error_details(error),
            )
            raise
        finally:
            await lock.release()
        return await self._get_execution(execution_id)

    async def cleanup_history(self) -> AutomationExecution:
        lock, execution_id = await self._start_locked_execution("CLEANUP")
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(
                days=self._settings.automation_execution_retention_days
            )
            async with self._session_factory() as session:
                result = await session.execute(
                    delete(AutomationExecution).where(
                        AutomationExecution.status != "RUNNING",
                        AutomationExecution.completed_at < cutoff,
                        AutomationExecution.id != execution_id,
                    )
                )
                deleted = result.rowcount or 0
                await session.commit()
            await self._finish_execution(
                execution_id,
                status_value="COMPLETED",
                fetched_count=deleted,
                processed_count=deleted,
            )
        except asyncio.CancelledError:
            await asyncio.shield(
                self._finish_execution(
                    execution_id,
                    status_value="FAILED",
                    error_details="History cleanup was cancelled during shutdown",
                )
            )
            raise
        except Exception as error:
            await self._finish_execution(
                execution_id,
                status_value="FAILED",
                failed_count=1,
                error_details=_error_details(error),
            )
            raise
        finally:
            await lock.release()
        return await self._get_execution(execution_id)

    async def recover_and_resume(self) -> None:
        await self.recover_abandoned()
        if await self.is_paused():
            return
        async with self._session_factory() as session:
            eligible = await session.scalar(
                select(func.count())
                .select_from(RawJob)
                .where(
                    RawJob.processing_status == "PENDING",
                    RawJob.processing_attempts < self._settings.processing_max_attempts,
                )
            )
            retryable = await session.scalar(
                select(func.count())
                .select_from(RawJob)
                .where(
                    RawJob.processing_status == "FAILED",
                    RawJob.processing_attempts < self._settings.processing_max_attempts,
                )
            )
        if (eligible or 0) + (retryable or 0) > 0:
            await self.run_processing()

    async def recover_abandoned(self) -> None:
        for execution_type, lock_name in _LOCK_NAMES.items():
            lock = PostgresAdvisoryLock(self._engine, lock_name)
            if not await lock.try_acquire():
                continue
            try:
                await self._recover_execution_type(execution_type)
            finally:
                await lock.release()

    async def is_paused(self) -> bool:
        async with self._session_factory() as session:
            state = await session.get(AutomationState, 1)
            return state.paused if state is not None else False

    async def set_paused(self, paused: bool) -> AutomationState:
        async with self._session_factory() as session:
            statement = (
                insert(AutomationState)
                .values(id=1, paused=paused, updated_at=func.now())
                .on_conflict_do_update(
                    index_elements=[AutomationState.id],
                    set_={"paused": paused, "updated_at": func.now()},
                )
            )
            await session.execute(statement)
            await session.commit()
            state = await session.get(AutomationState, 1)
            if state is None:
                raise RuntimeError("Automation state was not persisted")
            return state

    async def history(
        self, page: int, page_size: int
    ) -> tuple[list[AutomationExecution], int]:
        async with self._session_factory() as session:
            total = (
                await session.scalar(
                    select(func.count()).select_from(AutomationExecution)
                )
                or 0
            )
            executions = list(
                (
                    await session.scalars(
                        select(AutomationExecution)
                        .order_by(
                            AutomationExecution.started_at.desc(),
                            AutomationExecution.id,
                        )
                        .offset((page - 1) * page_size)
                        .limit(page_size)
                    )
                ).all()
            )
            return executions, total

    async def active_executions(self) -> list[AutomationExecution]:
        async with self._session_factory() as session:
            return list(
                (
                    await session.scalars(
                        select(AutomationExecution)
                        .where(AutomationExecution.status == "RUNNING")
                        .order_by(AutomationExecution.started_at)
                    )
                ).all()
            )

    async def _acquire_lock(self, execution_type: str) -> PostgresAdvisoryLock:
        lock = PostgresAdvisoryLock(self._engine, _LOCK_NAMES[execution_type])
        if not await lock.try_acquire():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A {execution_type.lower()} execution is already running",
            )
        return lock

    async def _start_locked_execution(
        self, execution_type: str, source_id: UUID | None = None
    ) -> tuple[PostgresAdvisoryLock, UUID]:
        lock = await self._acquire_lock(execution_type)
        try:
            execution_id = await self._begin_execution(execution_type, source_id)
        except BaseException:
            await lock.release()
            raise
        return lock, execution_id

    async def _begin_execution(
        self, execution_type: str, source_id: UUID | None = None
    ) -> UUID:
        async with self._session_factory() as session:
            execution = AutomationExecution(
                execution_type=execution_type,
                source_id=source_id,
                status="RUNNING",
                started_at=datetime.now(timezone.utc),
            )
            session.add(execution)
            await session.commit()
            return execution.id

    async def _finish_execution(
        self,
        execution_id: UUID,
        *,
        status_value: str,
        fetched_count: int = 0,
        accepted_count: int = 0,
        duplicate_count: int = 0,
        processed_count: int = 0,
        failed_count: int = 0,
        retry_count: int = 0,
        error_details: str | None = None,
    ) -> None:
        async with self._session_factory() as session:
            execution = await session.get(AutomationExecution, execution_id)
            if execution is None:
                raise RuntimeError(f"Automation execution disappeared: {execution_id}")
            execution.status = status_value
            execution.completed_at = datetime.now(timezone.utc)
            execution.fetched_count = fetched_count
            execution.accepted_count = accepted_count
            execution.duplicate_count = duplicate_count
            execution.processed_count = processed_count
            execution.failed_count = failed_count
            execution.retry_count = retry_count
            execution.error_details = error_details[:2000] if error_details else None
            await session.commit()

    async def _get_execution(self, execution_id: UUID) -> AutomationExecution:
        async with self._session_factory() as session:
            execution = await session.get(AutomationExecution, execution_id)
            if execution is None:
                raise RuntimeError(f"Automation execution disappeared: {execution_id}")
            return execution

    async def _recover_execution_type(self, execution_type: str) -> None:
        now = datetime.now(timezone.utc)
        message = "Abandoned execution recovered after its PostgreSQL lock was released"
        async with self._session_factory() as session:
            executions = list(
                (
                    await session.scalars(
                        select(AutomationExecution).where(
                            AutomationExecution.execution_type == execution_type,
                            AutomationExecution.status == "RUNNING",
                        )
                    )
                ).all()
            )
            for execution in executions:
                execution.status = "FAILED"
                execution.completed_at = now
                execution.failed_count = max(execution.failed_count, 1)
                execution.error_details = message

            if execution_type == "COLLECTION":
                runs = list(
                    (
                        await session.scalars(
                            select(CollectionRun).where(CollectionRun.status == "RUNNING")
                        )
                    ).all()
                )
                for run in runs:
                    run.status = "FAILED"
                    run.completed_at = now
                    run.failed_count = max(run.failed_count, 1)
                    run.error_message = message
                    if run.source_id is not None:
                        source = await session.get(JobSource, run.source_id)
                        if source is not None:
                            source.last_failed_collection_at = now
                            source.consecutive_failures += 1
                            source.last_error = message
                            source.last_execution_status = "FAILED"
            elif execution_type == "PROCESSING":
                runs = list(
                    (
                        await session.scalars(
                            select(ProcessingRun).where(ProcessingRun.status == "RUNNING")
                        )
                    ).all()
                )
                for run in runs:
                    run.status = "FAILED"
                    run.completed_at = now
                    run.failed_count = max(run.failed_count, 1)
                    run.error_message = message
                await session.execute(
                    update(RawJob)
                    .where(RawJob.processing_status == "PROCESSING")
                    .values(
                        processing_status="FAILED",
                        processing_error=message,
                        processed_at=None,
                    )
                )
            await session.commit()


def _default_registry() -> JobSourceRegistry:
    return JobSourceRegistry((RSSAtomAdapter(), JSONAPIAdapter()))


def _error_details(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"[:2000]
