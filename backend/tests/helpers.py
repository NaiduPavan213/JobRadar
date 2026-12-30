import asyncio
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.models.jobs import Job


def make_job(**overrides: Any) -> Job:
    values: dict[str, Any] = {
        "title": "Backend Engineer",
        "company": "Northstar Labs",
        "location": "New York",
        "work_mode": "remote",
        "employment_type": "full-time",
        "experience_min": 3,
        "experience_max": 5,
        "description": "Build and maintain backend services.",
        "skills": ["Python", "PostgreSQL"],
        "application_url": "https://example.test/apply",
        "canonical_url": "https://example.test/jobs/backend-engineer",
        "posted_at": datetime.now(timezone.utc),
        "relevance_score": 75.0,
    }
    values.update(overrides)
    return Job(**values)


def save_records(engine: AsyncEngine, *records: Any) -> list[UUID]:
    async def persist() -> list[UUID]:
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session:
            session.add_all(records)
            await session.flush()
            record_ids = [record.id for record in records]
            await session.commit()
            return record_ids

    return asyncio.run(persist())
