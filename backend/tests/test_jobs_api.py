from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models.catalog import CollectionRun, JobSource
from app.models.jobs import JobSourceMapping, SavedJob
from tests.helpers import make_job, save_records


def test_job_list_paginates_filters_and_sorts(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    now = datetime.now(timezone.utc)
    jobs = [
        make_job(
            title="Backend Engineer",
            location="New York",
            work_mode="remote",
            experience_min=3,
            experience_max=5,
            relevance_score=80,
            posted_at=now - timedelta(days=2),
        ),
        make_job(
            title="Frontend Engineer",
            company="River Labs",
            location="New York",
            work_mode="hybrid",
            experience_min=1,
            experience_max=3,
            relevance_score=60,
            posted_at=now - timedelta(days=1),
        ),
        make_job(
            title="Data Scientist",
            company="North Analytics",
            location="Seattle",
            work_mode="onsite",
            experience_min=5,
            experience_max=8,
            relevance_score=95,
            posted_at=now - timedelta(days=3),
        ),
    ]
    save_records(database_engine, *jobs)

    page = api_client.get("/api/jobs?page=1&page_size=2").json()
    assert page["total"] == 3
    assert page["page"] == 1
    assert page["total_pages"] == 2
    assert len(page["items"]) == 2
    assert page["items"][0]["title"] == "Frontend Engineer"

    filtered = api_client.get(
        "/api/jobs?location=new%20york&experience_min=2&experience_max=4"
        "&min_relevance_score=50&sort=relevance"
    ).json()
    assert filtered["total"] == 2
    assert filtered["items"][0]["title"] == "Backend Engineer"

    mode_filtered = api_client.get("/api/jobs?work_mode=HYBRID").json()
    assert mode_filtered["total"] == 1
    assert mode_filtered["items"][0]["title"] == "Frontend Engineer"

    searched = api_client.get("/api/jobs?search=data").json()
    assert [job["title"] for job in searched["items"]] == ["Data Scientist"]


def test_job_list_rejects_invalid_filters(api_client: TestClient) -> None:
    assert api_client.get("/api/jobs?experience_min=8&experience_max=2").status_code == 422
    assert api_client.get("/api/jobs?page_size=101").status_code == 422
    assert api_client.get("/api/jobs?unknown_filter=value").status_code == 422


def test_job_detail_returns_full_job_and_validates_ids(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    job = make_job()
    job_id = save_records(database_engine, job)[0]

    response = api_client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 200
    assert response.json()["description"] == job.description
    assert response.json()["skills"] == job.skills
    assert api_client.get(f"/api/jobs/{uuid4()}").status_code == 404
    assert api_client.get("/api/jobs/not-a-uuid").status_code == 422


def test_saving_and_unsaving_jobs_is_idempotent(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    job_id = save_records(database_engine, make_job())[0]

    first_save = api_client.post(f"/api/jobs/{job_id}/save")
    second_save = api_client.post(f"/api/jobs/{job_id}/save")
    assert first_save.status_code == second_save.status_code == 200
    assert first_save.json()["job_id"] == str(job_id)
    assert second_save.json()["saved_at"] == first_save.json()["saved_at"]

    unsave = api_client.delete(f"/api/jobs/{job_id}/save")
    repeated_unsave = api_client.delete(f"/api/jobs/{job_id}/save")
    assert unsave.status_code == repeated_unsave.status_code == 204
    assert api_client.post(f"/api/jobs/{uuid4()}/save").status_code == 404


def test_sources_and_paginated_collection_history(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    source = JobSource(
        name="Public careers",
        source_type="career_site",
        base_url="https://example.test",
    )
    source_id = save_records(database_engine, source)[0]
    save_records(
        database_engine,
        CollectionRun(source_id=source_id, status="COMPLETED", fetched_count=3, accepted_count=2),
        CollectionRun(source_id=source_id, status="FAILED", fetched_count=1, failed_count=1),
    )

    sources = api_client.get("/api/sources")
    runs = api_client.get("/api/collection/runs?page=1&page_size=1")
    assert sources.status_code == 200
    assert sources.json()[0]["name"] == "Public careers"
    assert runs.status_code == 200
    assert runs.json()["total"] == 2
    assert runs.json()["total_pages"] == 2
