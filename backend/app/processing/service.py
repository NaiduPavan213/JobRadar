import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import selectinload

from app.automation.locks import PostgresAdvisoryLock
from app.core.config import Settings
from app.models.catalog import RawJob
from app.models.jobs import Job, JobSourceMapping
from app.models.preferences import UserPreference
from app.models.processing import JobDuplicateCandidate, ProcessingRun
from app.processing.classification import classify_job
from app.processing.deduplication import (
    acquire_identity_locks,
    find_duplicate,
    identity_lock_keys,
)
from app.processing.experience import classify_experience
from app.processing.normalization import (
    NormalizationError,
    normalize_identity,
    normalize_job_payload,
)
from app.processing.preferences import PreferenceProfile, profile_from_preference
from app.processing.scoring import ScoreWeights, score_job
from app.processing.skills import extract_skills

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _RecordResult:
    processed: bool = False
    duplicate: bool = False
    failed: bool = False


class ProcessingService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings

    async def process_pending(
        self,
        batch_size: int | None = None,
        *,
        lock_already_held: bool = False,
    ) -> ProcessingRun:
        limit = batch_size or self._settings.processing_batch_size
        lock: PostgresAdvisoryLock | None = None
        if not lock_already_held:
            engine = self._engine()
            lock = PostgresAdvisoryLock(engine, "jobradar:processing-cycle")
            if not await lock.try_acquire():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A processing run is already in progress",
                )
        try:
            return await self._process_pending(limit)
        finally:
            if lock is not None:
                await lock.release()

    async def _process_pending(self, limit: int) -> ProcessingRun:
        run = ProcessingRun(
            status="RUNNING",
            started_at=datetime.now(timezone.utc),
            batch_size=limit,
        )
        self._session.add(run)
        await self._session.commit()

        try:
            preference = await self._session.scalar(
                select(UserPreference)
                .order_by(UserPreference.updated_at.desc(), UserPreference.id)
                .limit(1)
            )
            profile = profile_from_preference(preference)
            eligible = self._eligible_raw_jobs()
            eligible_count = (
                await self._session.scalar(
                    select(func.count()).select_from(RawJob).where(eligible)
                )
                or 0
            )
            records = list(
                (
                    await self._session.scalars(
                        select(RawJob)
                        .options(selectinload(RawJob.source))
                        .where(eligible)
                        .order_by(RawJob.discovered_at, RawJob.id)
                        .with_for_update(skip_locked=True)
                        .limit(limit)
                    )
                ).all()
            )

            results: list[_RecordResult] = []
            run.retry_count = sum(
                max(raw_job.processing_attempts, 0) for raw_job in records
            )
            for raw_job in records:
                results.append(await self._process_record(raw_job, profile))

            run.fetched_count = len(records)
            run.processed_count = sum(result.processed for result in results)
            run.duplicate_count = sum(result.duplicate for result in results)
            run.failed_count = sum(result.failed for result in results)
            run.skipped_count = max(eligible_count - len(records), 0)
            run.completed_at = datetime.now(timezone.utc)
            if run.failed_count and (run.processed_count or run.duplicate_count):
                run.status = "PARTIAL"
                run.error_message = f"{run.failed_count} record(s) failed processing"
            elif run.failed_count:
                run.status = "FAILED"
                run.error_message = f"{run.failed_count} record(s) failed processing"
            else:
                run.status = "COMPLETED"
                run.error_message = None
            await self._session.commit()
            logger.info(
                "Job processing run completed",
                extra={
                    "run_id": str(run.id),
                    "status": run.status,
                    "fetched_count": run.fetched_count,
                    "processed_count": run.processed_count,
                    "duplicate_count": run.duplicate_count,
                    "failed_count": run.failed_count,
                    "skipped_count": run.skipped_count,
                },
            )
            return run
        except asyncio.CancelledError:
            await self._session.rollback()
            try:
                failed_run = await self._session.get(ProcessingRun, run.id)
                if failed_run is not None:
                    failed_run.status = "FAILED"
                    failed_run.completed_at = datetime.now(timezone.utc)
                    failed_run.error_message = "Processing cancelled during shutdown"
                    await self._session.commit()
            except SQLAlchemyError:
                await self._session.rollback()
                logger.exception(
                    "Could not persist cancelled processing run",
                    extra={"run_id": str(run.id)},
                )
            raise
        except Exception as error:
            await self._session.rollback()
            try:
                failed_run = await self._session.get(ProcessingRun, run.id)
                if failed_run is not None:
                    failed_run.status = "FAILED"
                    failed_run.completed_at = datetime.now(timezone.utc)
                    failed_run.error_message = (
                        f"Processing run aborted ({type(error).__name__})"
                    )
                    await self._session.commit()
            except SQLAlchemyError:
                await self._session.rollback()
                logger.exception(
                    "Could not persist failed processing run",
                    extra={"run_id": str(run.id)},
                )
            logger.exception(
                "Job processing run failed",
                extra={"run_id": str(run.id), "error_type": type(error).__name__},
            )
            raise

    def _engine(self) -> AsyncEngine:
        engine = self._session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError("ProcessingService requires an async SQLAlchemy engine")
        return engine

    async def _process_record(
        self, raw_job: RawJob, profile: PreferenceProfile
    ) -> _RecordResult:
        attempt = raw_job.processing_attempts + 1
        try:
            async with self._session.begin_nested():
                raw_job.processing_status = "PROCESSING"
                raw_job.processing_attempts = attempt
                raw_job.processing_error = None
                raw_job.processed_at = None

                normalized = normalize_job_payload(raw_job.raw_payload)
                skills = extract_skills(
                    f"{normalized.title}\n{normalized.description}\n"
                    f"{normalized.experience_text}",
                    normalized.skills,
                )
                experience = classify_experience(
                    normalized.title,
                    f"{normalized.description}\n{normalized.experience_text}",
                    normalized.experience_min,
                    normalized.experience_max,
                )
                classification = classify_job(
                    normalized.title, normalized.description, skills
                )
                await acquire_identity_locks(
                    self._session,
                    identity_lock_keys(
                        raw_job.source_id, raw_job.external_id, normalized
                    ),
                )
                duplicate = await find_duplicate(
                    self._session,
                    raw_job.source_id,
                    raw_job.external_id,
                    normalized,
                )

                if duplicate.job is not None:
                    await self._attach_source_mapping(
                        duplicate.job,
                        raw_job.source_id,
                        raw_job.external_id,
                        normalized.application_url,
                    )
                    raw_job.processing_status = "PROCESSED"
                    raw_job.processing_error = None
                    raw_job.processed_at = datetime.now(timezone.utc)
                    await self._session.flush()
                    return _RecordResult(duplicate=True)

                score = score_job(
                    normalized,
                    skills,
                    classification.primary_category,
                    experience,
                    profile,
                    weights=ScoreWeights(
                        technology=self._settings.processing_weight_technology,
                        experience=self._settings.processing_weight_experience,
                        role=self._settings.processing_weight_role,
                        location=self._settings.processing_weight_location,
                        freshness=self._settings.processing_weight_freshness,
                    ),
                )
                job = Job(
                    title=normalized.title,
                    company=normalized.company,
                    location=normalized.location,
                    normalized_title=normalize_identity(normalized.title),
                    normalized_company=normalize_identity(normalized.company),
                    normalized_location=normalize_identity(normalized.location),
                    work_mode=normalized.work_mode,
                    employment_type=normalized.employment_type,
                    experience_min=experience.minimum,
                    experience_max=experience.maximum,
                    experience_category=experience.category.value,
                    description=normalized.description,
                    skills=skills,
                    application_url=normalized.application_url,
                    canonical_url=normalized.canonical_url,
                    posted_at=normalized.posted_at,
                    discovered_at=raw_job.discovered_at,
                    relevance_score=score.total,
                    primary_category=classification.primary_category.value,
                    secondary_tags=classification.secondary_tags,
                    score_breakdown=score.breakdown,
                    score_reasons=score.reasons,
                    processed_at=datetime.now(timezone.utc),
                )
                self._session.add(job)
                await self._session.flush()
                await self._attach_source_mapping(
                    job,
                    raw_job.source_id,
                    raw_job.external_id,
                    normalized.application_url,
                )
                self._session.add_all(
                    [
                        JobDuplicateCandidate(
                            job_id=job.id,
                            candidate_job_id=candidate.job.id,
                            similarity_score=candidate.similarity,
                        )
                        for candidate in duplicate.candidates
                    ]
                )
                raw_job.processing_status = "PROCESSED"
                raw_job.processing_error = None
                raw_job.processed_at = datetime.now(timezone.utc)
                await self._session.flush()
                return _RecordResult(processed=True)
        except Exception as error:
            await self._session.refresh(raw_job)
            raw_job.processing_status = "FAILED"
            raw_job.processing_attempts = attempt
            raw_job.processing_error = _processing_error_message(error)
            raw_job.processed_at = None
            await self._session.flush()
            logger.warning(
                "Raw job processing failed",
                extra={
                    "raw_job_id": str(raw_job.id),
                    "source_id": str(raw_job.source_id),
                    "error_type": type(error).__name__,
                    "attempt": attempt,
                },
            )
            return _RecordResult(failed=True)

    async def _attach_source_mapping(
        self,
        job: Job,
        source_id: UUID,
        external_id: str | None,
        source_url: str | None,
    ) -> None:
        if external_id is not None:
            existing_external = await self._session.scalar(
                select(JobSourceMapping).where(
                    JobSourceMapping.source_id == source_id,
                    JobSourceMapping.external_id == external_id,
                )
            )
            if existing_external is not None:
                if existing_external.job_id != job.id:
                    raise ValueError("Source external ID is already mapped to another job")
                return
        existing_job_source = await self._session.scalar(
            select(JobSourceMapping).where(
                JobSourceMapping.job_id == job.id,
                JobSourceMapping.source_id == source_id,
            )
        )
        if existing_job_source is not None:
            return
        self._session.add(
            JobSourceMapping(
                job_id=job.id,
                source_id=source_id,
                external_id=external_id,
                source_url=source_url,
            )
        )

    def _eligible_raw_jobs(self):
        return or_(
            RawJob.processing_status.in_(("PENDING", "PROCESSING")),
            and_(
                RawJob.processing_status == "FAILED",
                RawJob.processing_attempts < self._settings.processing_max_attempts,
            ),
        )


def _processing_error_message(error: Exception) -> str:
    if isinstance(error, NormalizationError):
        return str(error)[:500]
    return f"Record processing failed ({type(error).__name__})"


async def list_processing_runs(
    session: AsyncSession, page: int, page_size: int
) -> tuple[list[ProcessingRun], int]:
    total = await session.scalar(select(func.count()).select_from(ProcessingRun)) or 0
    statement = (
        select(ProcessingRun)
        .order_by(ProcessingRun.started_at.desc(), ProcessingRun.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    runs = list((await session.scalars(statement)).all())
    return runs, total


async def get_processing_run(
    session: AsyncSession, run_id: UUID
) -> ProcessingRun:
    run = await session.get(ProcessingRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Processing run not found"
        )
    return run