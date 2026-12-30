import asyncio
import logging
from datetime import datetime, timezone
from typing import Awaitable, Callable

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.schedulers.base import STATE_PAUSED
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.automation.service import AutomationService
from app.collection.adapters.registry import JobSourceRegistry
from app.core.config import Settings
from app.models.automation import AutomationExecution

logger = logging.getLogger(__name__)


class AutomationRuntime:
    def __init__(
        self,
        engine: AsyncEngine,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        registry_factory: Callable[[], JobSourceRegistry] | None = None,
    ) -> None:
        self._settings = settings
        self.service = AutomationService(
            engine, session_factory, settings, registry_factory=registry_factory
        )
        self._scheduler = AsyncIOScheduler(timezone=timezone.utc)
        self._active_tasks: set[asyncio.Task[object]] = set()
        self._started = False
        self._stopping = False

    @property
    def scheduler_running(self) -> bool:
        return self._scheduler.running

    def start(self) -> bool:
        if self._started or self._scheduler.running:
            return False
        self._stopping = False
        self._scheduler.add_job(
            self._run_startup_recovery,
            "date",
            run_date=datetime.now(timezone.utc),
            id="jobradar-startup-recovery",
            replace_existing=True,
            max_instances=1,
        )
        self._scheduler.add_job(
            self._run_collection,
            IntervalTrigger(hours=self._settings.collection_interval_hours),
            id="jobradar-collection",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )
        self._scheduler.add_job(
            self._run_source_health,
            IntervalTrigger(hours=self._settings.source_health_interval_hours),
            id="jobradar-source-health",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )
        self._scheduler.add_job(
            self._run_cleanup,
            IntervalTrigger(hours=self._settings.automation_cleanup_interval_hours),
            id="jobradar-execution-cleanup",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )
        self._scheduler.start()
        self._started = True
        logger.info(
            "JobRadar automation scheduler started",
            extra={
                "collection_interval_hours": self._settings.collection_interval_hours,
                "source_health_interval_hours": self._settings.source_health_interval_hours,
                "cleanup_interval_hours": self._settings.automation_cleanup_interval_hours,
            },
        )
        return True

    async def shutdown(self) -> None:
        if not self._scheduler.running:
            return
        self._stopping = True
        self._scheduler.pause()
        active = [task for task in self._active_tasks if not task.done()]
        if active:
            _, pending = await asyncio.wait(
                active,
                timeout=self._settings.automation_shutdown_timeout_seconds,
            )
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        self._scheduler.shutdown(wait=False)
        await asyncio.sleep(0)
        self._started = False
        logger.info("JobRadar automation scheduler stopped")

    async def pause(self):
        state = await self.service.set_paused(True)
        if self._scheduler.running:
            self._scheduler.pause()
        return state

    async def resume(self):
        state = await self.service.set_paused(False)
        if self._scheduler.running and self._scheduler.state == STATE_PAUSED:
            self._scheduler.resume()
        return state

    async def status(self) -> dict[str, object]:
        paused = await self.service.is_paused()
        jobs = {
            "collection": self._scheduler.get_job("jobradar-collection"),
            "source_health": self._scheduler.get_job("jobradar-source-health"),
            "cleanup": self._scheduler.get_job("jobradar-execution-cleanup"),
        }
        active = await self.service.active_executions()
        return {
            "automation_enabled": self._settings.automation_enabled,
            "scheduler_running": self.scheduler_running,
            "paused": paused,
            "schedules": {
                "collection": f"every {self._settings.collection_interval_hours} hour(s)",
                "processing": "after successful collection and on startup recovery",
                "source_health": (
                    f"every {self._settings.source_health_interval_hours} hour(s)"
                ),
                "cleanup": (
                    f"every {self._settings.automation_cleanup_interval_hours} hour(s)"
                ),
            },
            "next_runs": {
                name: job.next_run_time if job is not None else None
                for name, job in jobs.items()
            },
            "active_executions": active,
        }

    async def trigger(
        self, execution_type: str, source_id=None
    ) -> tuple[AutomationExecution | None, AutomationExecution | None]:
        result = await self.service.trigger(execution_type, source_id)
        return result.collection, result.processing

    async def _run_startup_recovery(self) -> None:
        await self._run_guarded(
            "startup recovery", self.service.recover_and_resume, respect_pause=False
        )

    async def _run_collection(self) -> None:
        async def operation() -> None:
            await self.service.trigger("COLLECTION")

        await self._run_guarded("scheduled collection", operation)

    async def _run_source_health(self) -> None:
        await self._run_guarded(
            "source health check", self.service.run_source_health_check
        )

    async def _run_cleanup(self) -> None:
        await self._run_guarded("execution cleanup", self.service.cleanup_history)

    async def _run_guarded(
        self,
        label: str,
        operation: Callable[[], Awaitable[object]],
        *,
        respect_pause: bool = True,
    ) -> None:
        if self._stopping:
            return
        task = asyncio.current_task()
        if task is not None:
            self._active_tasks.add(task)
        try:
            if respect_pause and await self.service.is_paused():
                logger.info("Skipping scheduled automation while paused", extra={"job": label})
                return
            await operation()
        except HTTPException as error:
            if error.status_code == 409:
                logger.info("Skipping overlapping automation", extra={"job": label})
                return
            logger.exception(
                "Scheduled automation failed",
                extra={"job": label, "status_code": error.status_code},
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Scheduled automation failed", extra={"job": label})
        finally:
            if task is not None:
                self._active_tasks.discard(task)
