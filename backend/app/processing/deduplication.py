from dataclasses import dataclass
from difflib import SequenceMatcher
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.jobs import Job, JobSourceMapping
from app.processing.normalization import NormalizedJobData, normalize_identity

FUZZY_CANDIDATE_THRESHOLD = 0.84
MAX_FUZZY_CANDIDATES = 100


@dataclass(frozen=True, slots=True)
class DuplicateCandidate:
    job: Job
    similarity: float


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    job: Job | None
    match_type: str | None
    candidates: tuple[DuplicateCandidate, ...] = ()


def identity_lock_keys(
    source_id: UUID,
    external_id: str | None,
    job: NormalizedJobData,
) -> tuple[str, ...]:
    keys = [f"fields:{normalize_identity(job.company)}|{normalize_identity(job.title)}|{normalize_identity(job.location)}"]
    if external_id:
        keys.append(f"source:{source_id}:{external_id}")
    if job.canonical_url:
        keys.append(f"url:{job.canonical_url}")
    return tuple(sorted(keys))


async def acquire_identity_locks(session: AsyncSession, keys: tuple[str, ...]) -> None:
    for key in keys:
        await session.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0)))
        )


async def find_duplicate(
    session: AsyncSession,
    source_id: UUID,
    external_id: str | None,
    job: NormalizedJobData,
) -> DuplicateMatch:
    if external_id:
        source_match = await session.scalar(
            select(Job)
            .join(JobSourceMapping, JobSourceMapping.job_id == Job.id)
            .where(
                JobSourceMapping.source_id == source_id,
                JobSourceMapping.external_id == external_id,
            )
            .limit(1)
        )
        if source_match is not None:
            return DuplicateMatch(source_match, "source_external_id")

    if job.canonical_url:
        url_match = await session.scalar(
            select(Job).where(Job.canonical_url == job.canonical_url).limit(1)
        )
        if url_match is not None:
            return DuplicateMatch(url_match, "canonical_url")

    company_identity = normalize_identity(job.company)
    title_identity = normalize_identity(job.title)
    location_identity = normalize_identity(job.location)
    normalized_match = await session.scalar(
        select(Job)
        .where(
            _normalized_equals(Job.normalized_company, Job.company, company_identity),
            _normalized_equals(Job.normalized_title, Job.title, title_identity),
            _normalized_equals(Job.normalized_location, Job.location, location_identity),
        )
        .limit(1)
    )
    if normalized_match is not None:
        return DuplicateMatch(normalized_match, "company_title_location")

    candidates = await _fuzzy_candidates(
        session, company_identity, title_identity, location_identity
    )
    return DuplicateMatch(None, None, tuple(candidates))


def _normalized_equals(normalized_column, source_column, identity: str):
    return or_(
        normalized_column == identity,
        normalized_column.is_(None)
        & (func.lower(func.trim(source_column)) == identity),
    )


async def _fuzzy_candidates(
    session: AsyncSession,
    company: str,
    title: str,
    location: str,
) -> list[DuplicateCandidate]:
    query = (
        select(Job)
        .where(
            or_(
                _normalized_equals(Job.normalized_company, Job.company, company),
                _normalized_equals(
                    Job.normalized_location, Job.location, location
                ),
            )
        )
        .order_by(Job.updated_at.desc(), Job.id)
        .limit(MAX_FUZZY_CANDIDATES)
    )
    candidates: list[DuplicateCandidate] = []
    for existing in (await session.scalars(query)).all():
        company_similarity = SequenceMatcher(
            None, company, normalize_identity(existing.company)
        ).ratio()
        title_similarity = SequenceMatcher(
            None, title, normalize_identity(existing.title)
        ).ratio()
        location_similarity = SequenceMatcher(
            None, location, normalize_identity(existing.location)
        ).ratio()
        similarity = (
            company_similarity * 0.45
            + title_similarity * 0.4
            + location_similarity * 0.15
        )
        if (
            similarity >= FUZZY_CANDIDATE_THRESHOLD
            and company_similarity >= 0.72
            and title_similarity >= 0.72
        ):
            candidates.append(
                DuplicateCandidate(existing, round(similarity, 4))
            )
    return candidates