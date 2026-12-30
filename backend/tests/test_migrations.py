import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_initial_migration_creates_expected_schema(database_engine: AsyncEngine) -> None:
    async def inspect_schema() -> dict[str, object]:
        async with database_engine.connect() as connection:
            schema = await connection.run_sync(
                lambda sync_connection: _schema_details(inspect(sync_connection))
            )
            revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
        assert revision is not None
        schema["revision"] = revision
        return schema

    schema = asyncio.run(inspect_schema())
    tables = schema["tables"]

    assert {
        "job_sources",
        "collection_runs",
        "raw_jobs",
        "jobs",
        "job_source_mappings",
        "saved_jobs",
        "job_applications",
        "user_preferences",
        "processing_runs",
        "job_duplicate_candidates",
        "automation_executions",
        "automation_state",
    }.issubset(tables)
    assert {
        "ix_jobs_title",
        "ix_jobs_company",
        "ix_jobs_location",
        "ix_jobs_posted_at",
        "ix_jobs_discovered_at",
        "ix_jobs_relevance_score",
    }.issubset(schema["job_indexes"])
    assert "application_status" in schema["enum_names"]
    assert schema["revision"]
    assert schema["skills_is_jsonb"]
    assert schema["raw_payload_is_jsonb"]
    assert "uq_saved_jobs_job_id" in schema["saved_unique_constraints"]
    assert schema["run_source_delete_rule"] == "SET NULL"
    assert schema["source_configuration_is_jsonb"]
    assert "uq_collection_runs_active_source" in schema["run_indexes"]
    assert {
        "ix_jobs_normalized_company_title_location",
        "ix_jobs_primary_category",
        "ix_jobs_experience_category",
    }.issubset(schema["job_indexes"])
    assert "ix_raw_jobs_processing_status_discovered_at" in schema["raw_indexes"]
    assert {
        "ix_automation_executions_type_started",
        "ix_automation_executions_status_started",
        "ix_automation_executions_source_id",
        "uq_automation_executions_active_type",
    }.issubset(schema["automation_indexes"])
    assert {
        "ix_collection_runs_status_started"
    }.issubset(schema["run_indexes"])
    assert "ix_processing_runs_status_started" in schema["processing_indexes"]
    assert {
        "last_successful_collection_at",
        "last_failed_collection_at",
        "consecutive_failures",
        "last_error",
        "last_execution_status",
    }.issubset(schema["source_health_columns"])
    assert schema["collection_retry_count_exists"]
    assert schema["processing_retry_count_exists"]


def test_initial_migration_can_be_downgraded_and_reapplied(
    database_engine: AsyncEngine, clean_test_database: None
) -> None:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    command.downgrade(config, "base")

    async def verify_removed() -> tuple[set[str], set[str]]:
        async with database_engine.connect() as connection:
            return await connection.run_sync(
                lambda sync_connection: (
                    set(inspect(sync_connection).get_table_names()),
                    {enum["name"] for enum in inspect(sync_connection).get_enums()},
                )
            )

    tables, enum_names = asyncio.run(verify_removed())
    assert "jobs" not in tables
    assert "application_status" not in enum_names

    command.upgrade(config, "head")


def _schema_details(inspector) -> dict[str, object]:
    raw_payload = next(
        column["type"]
        for column in inspector.get_columns("raw_jobs")
        if column["name"] == "raw_payload"
    )
    skills = next(
        column["type"]
        for column in inspector.get_columns("jobs")
        if column["name"] == "skills"
    )
    run_source = next(
        foreign_key
        for foreign_key in inspector.get_foreign_keys("collection_runs")
        if foreign_key["constrained_columns"] == ["source_id"]
    )
    return {
        "tables": set(inspector.get_table_names()),
        "job_indexes": {index["name"] for index in inspector.get_indexes("jobs")},
        "run_indexes": {
            index["name"] for index in inspector.get_indexes("collection_runs")
        },
        "processing_indexes": {
            index["name"] for index in inspector.get_indexes("processing_runs")
        },
        "raw_indexes": {index["name"] for index in inspector.get_indexes("raw_jobs")},
        "automation_indexes": {
            index["name"] for index in inspector.get_indexes("automation_executions")
        },
        "source_health_columns": {
            column["name"] for column in inspector.get_columns("job_sources")
        },
        "collection_retry_count_exists": "retry_count"
        in {
            column["name"]
            for column in inspector.get_columns("collection_runs")
        },
        "processing_retry_count_exists": "retry_count"
        in {
            column["name"]
            for column in inspector.get_columns("processing_runs")
        },
        "enum_names": {enum["name"] for enum in inspector.get_enums()},
        "skills_is_jsonb": isinstance(skills, JSONB),
        "raw_payload_is_jsonb": isinstance(raw_payload, JSONB),
        "source_configuration_is_jsonb": isinstance(
            next(
                column["type"]
                for column in inspector.get_columns("job_sources")
                if column["name"] == "configuration"
            ),
            JSONB,
        ),
        "saved_unique_constraints": {
            constraint["name"] for constraint in inspector.get_unique_constraints("saved_jobs")
        },
        "run_source_delete_rule": run_source["options"]["ondelete"],
    }
