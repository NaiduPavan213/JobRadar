import asyncio
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

TEST_DATABASE_URL = os.getenv("JOBRADAR_TEST_DATABASE_URL")
if TEST_DATABASE_URL:
    test_url = make_url(TEST_DATABASE_URL)
    if test_url.database != "jobradar_test":
        raise pytest.UsageError(
            "JOBRADAR_TEST_DATABASE_URL must point to the isolated jobradar_test database"
        )
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL
    os.environ["AUTOMATION_ENABLED"] = "false"

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def test_database_url() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("Set JOBRADAR_TEST_DATABASE_URL to the isolated jobradar_test database")
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
def database_engine(test_database_url: str) -> Iterator[AsyncEngine]:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    command.upgrade(config, "head")
    engine = create_async_engine(test_database_url, poolclass=NullPool)
    yield engine
    asyncio.run(engine.dispose())


@pytest.fixture
def clean_test_database(database_engine: AsyncEngine, test_database_url: str) -> None:
    if make_url(test_database_url).database != "jobradar_test":
        raise RuntimeError("Refusing to clear tables outside jobradar_test")

    async def clear_tables() -> None:
        async with database_engine.begin() as connection:
            await connection.execute(
                text(
                    "TRUNCATE TABLE automation_executions, automation_state, "
                    "processing_runs, job_duplicate_candidates, "
                    "user_preferences, job_applications, saved_jobs, "
                    "job_source_mappings, raw_jobs, collection_runs, jobs, job_sources "
                    "CASCADE"
                )
            )

    asyncio.run(clear_tables())


@pytest.fixture
def api_client(
    database_engine: AsyncEngine, clean_test_database: None
) -> Iterator[TestClient]:
    from app.db.session import get_db
    from app.main import app

    session_factory = async_sessionmaker(database_engine, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)
