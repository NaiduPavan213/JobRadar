from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models.application import JobApplication
from app.models.jobs import SavedJob
from tests.helpers import make_job, save_records


def test_application_creation_and_update(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    job_id = save_records(database_engine, make_job())[0]

    created = api_client.post(
        "/api/applications",
        json={"job_id": str(job_id), "notes": "Applied online"},
    )
    assert created.status_code == 201
    application = created.json()
    assert application["status"] == "APPLIED"
    assert application["applied_at"] is not None
    assert application["job"]["id"] == str(job_id)

    updated = api_client.patch(
        f"/api/applications/{application['id']}",
        json={"status": "INTERVIEW", "notes": "First round scheduled"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "INTERVIEW"
    assert updated.json()["notes"] == "First round scheduled"

    listing = api_client.get("/api/applications?page=1&page_size=1")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["id"] == application["id"]


def test_application_validation_and_missing_records(api_client: TestClient) -> None:
    assert api_client.post("/api/applications", json={"job_id": "bad"}).status_code == 422
    assert (
        api_client.post(
            "/api/applications",
            json={"job_id": str(uuid4()), "unexpected": "value"},
        ).status_code
        == 422
    )
    assert (
        api_client.post(
            "/api/applications",
            json={"job_id": str(uuid4()), "status": "NOT_A_STATUS"},
        ).status_code
        == 422
    )
    assert (
        api_client.post("/api/applications", json={"job_id": str(uuid4())}).status_code
        == 404
    )
    assert (
        api_client.patch(f"/api/applications/{uuid4()}", json={}).status_code == 422
    )
    assert (
        api_client.patch("/api/applications/not-a-uuid", json={"notes": "update"}).status_code
        == 422
    )


def test_dashboard_summary_counts_jobs_saves_and_statuses(
    api_client: TestClient, database_engine: AsyncEngine
) -> None:
    now = datetime.now(timezone.utc)
    recent_job = make_job(posted_at=now, relevance_score=20)
    old_job = make_job(
        title="Older role",
        posted_at=now - timedelta(days=30),
        discovered_at=now - timedelta(days=30),
    )
    recent_job_id, old_job_id = save_records(database_engine, recent_job, old_job)
    application = JobApplication(
        job_id=recent_job_id,
        status="APPLIED",
        applied_at=now,
    )
    offer = JobApplication(job_id=old_job_id, status="OFFER")
    save_records(database_engine, application, offer, SavedJob(job_id=recent_job_id))

    summary = api_client.get("/api/dashboard/summary")
    assert summary.status_code == 200
    assert summary.json()["total_jobs"] == 2
    assert summary.json()["recently_discovered_jobs"] == 1
    assert summary.json()["saved_jobs"] == 1
    assert summary.json()["application_counts"]["APPLIED"] == 1
    assert summary.json()["application_counts"]["OFFER"] == 1
    assert summary.json()["application_counts"]["REJECTED"] == 0
