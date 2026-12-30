# JobRadar

JobRadar is a modular monolith for job discovery and application tracking. It collects from configured permitted RSS/Atom feeds and JSON APIs, then normalizes, classifies, deduplicates, and scores collected jobs. Phase 5 adds in-process APScheduler automation with PostgreSQL-backed coordination and execution history. It does not include job-platform scraping, AI matching, authentication, Redis, Celery, Kafka, or microservices.

## Prerequisites

- Python 3.12+
- Node.js 20.19+ or 22.12+
- PostgreSQL

## Backend

From the repository root, create a virtual environment, install dependencies, and configure the backend environment:

```powershell
py -3.12 -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

Edit `backend\.env` and set `DATABASE_URL` to your local PostgreSQL database. The example contains placeholders, not usable credentials. Ensure the database named in the URL exists.

Apply the initial database schema from the repository root:

```powershell
alembic -c backend\alembic.ini upgrade head
```

Start the API from the repository root:

```powershell
uvicorn app.main:app --app-dir backend --reload
```

The API includes `GET /api/health`, job search/detail/save, dashboard summary, application tracking, source listing and health, collection endpoints, and automation endpoints. No source URLs or credentials are preconfigured. Register a source in `job_sources` only after verifying that its RSS/Atom feed or JSON API permits your intended use. For example, replace the URL placeholder with a verified permitted feed URL in pgAdmin or `psql`:

```sql
INSERT INTO job_sources (name, source_type, base_url, configuration, enabled)
VALUES ('Permitted feed', 'rss', '<verified-feed-url>', '{}'::jsonb, true);
```

Select `source_type` as `rss` or `json_api`; JSON API configuration may set `items_path` and `external_id_field`. For example, a JSON configuration can be shaped like `{"items_path":"results.jobs","external_id_field":"id"}` when those paths match the documented response from your permitted API.

Set credentials outside source code. Source configuration can reference a header environment variable, for example `{"header_env":{"Authorization":"JOBRADAR_SOURCE_TOKEN"}}`; the corresponding `JOBRADAR_SOURCE_TOKEN` value can be set in the backend `.env` or the process environment. Header values are redacted from `GET /api/sources`. RSS feeds normally need no credentials. Do not configure sources that require bypassing authentication, CAPTCHAs, paywalls, anti-bot controls, or rate limits.

Trigger collection for all enabled sources or a specific source:

```powershell
Invoke-RestMethod -Method Post http://localhost:8000/api/collection/trigger
Invoke-RestMethod -Method Post http://localhost:8000/api/collection/trigger `
  -ContentType "application/json" -Body '{"source_id":"<registered-source-uuid>"}'
Invoke-RestMethod http://localhost:8000/api/collection/runs
```

Collection uses bounded concurrency, response-size limits, timeouts, and retries for transient HTTP/network failures. It stores the original source records in `raw_jobs`; processing is a separate manual step.

## Processing collected jobs

Trigger processing of pending and retryable raw jobs:

```powershell
Invoke-RestMethod -Method Post http://localhost:8000/api/processing/trigger
Invoke-RestMethod -Method Post http://localhost:8000/api/processing/trigger `
  -ContentType "application/json" -Body '{"batch_size":100}'
Invoke-RestMethod http://localhost:8000/api/processing/runs
Invoke-RestMethod http://localhost:8000/api/processing/runs/<run-uuid>
```

Processing normalizes and validates records, extracts known skills and experience, classifies roles, stores relevance scores with their component breakdown and reasons, and links exact duplicates to existing jobs. Similar but uncertain records are retained as duplicate candidates rather than merged. Failed records are isolated, retried up to `PROCESSING_MAX_ATTEMPTS`, and reported in the run statistics. The batch size is configurable with `PROCESSING_BATCH_SIZE` (1–500).

Scoring uses the latest `user_preferences` record when present; otherwise it uses the built-in default profile. The score weights can be adjusted with `PROCESSING_WEIGHT_TECHNOLOGY`, `PROCESSING_WEIGHT_EXPERIENCE`, `PROCESSING_WEIGHT_ROLE`, `PROCESSING_WEIGHT_LOCATION`, and `PROCESSING_WEIGHT_FRESHNESS`. The processing API remains available for manual use; background automation also invokes it after successful collection.

## Background automation

When `AUTOMATION_ENABLED=true`, FastAPI starts an asynchronous APScheduler during lifespan startup and shuts it down gracefully. Default schedules are:

- Collect enabled sources every 2 hours.
- Process eligible raw records after a collection cycle completes successfully.
- Refresh source-health summaries every 6 hours. Health is derived from persisted collection outcomes; this job does not make additional external requests.
- Clean up old automation execution records every 24 hours. Existing collection and processing histories are retained.

Example environment settings are in `backend\.env.example`. Schedules and retention are configurable with `COLLECTION_INTERVAL_HOURS`, `SOURCE_HEALTH_INTERVAL_HOURS`, `AUTOMATION_CLEANUP_INTERVAL_HOURS`, and `AUTOMATION_EXECUTION_RETENTION_DAYS`. Collection concurrency, HTTP timeouts, retries, retry backoff, and processing batch/retry limits use the existing `COLLECTION_*` and `PROCESSING_*` settings.

Scheduled pause state and execution history are stored in PostgreSQL. PostgreSQL advisory locks coordinate multiple application instances and prevent overlapping collection or processing cycles. Startup recovery marks abandoned running executions when their coordination lock is free, releases stranded source runs, and resumes eligible raw jobs. Transient HTTP errors use the existing bounded exponential retry policy and honor `Retry-After`; permanent HTTP errors and invalid source configuration are not retried. Processing failures remain isolated per raw record and are retried only up to `PROCESSING_MAX_ATTEMPTS`.

Pause and resume scheduled work, inspect status/history, and trigger a collection-plus-processing cycle:

```powershell
Invoke-RestMethod http://localhost:8000/api/automation/status
Invoke-RestMethod -Method Post http://localhost:8000/api/automation/pause
Invoke-RestMethod -Method Post http://localhost:8000/api/automation/resume
Invoke-RestMethod http://localhost:8000/api/automation/history
Invoke-RestMethod -Method Post http://localhost:8000/api/automation/trigger
Invoke-RestMethod -Method Post http://localhost:8000/api/automation/trigger `
  -ContentType "application/json" -Body '{"execution_type":"PROCESSING"}'
Invoke-RestMethod http://localhost:8000/api/sources/health
```

The collection trigger accepts an optional `source_id`; it returns HTTP 409 if another collection cycle is active. Pausing affects scheduled work, not manual triggers. Interactive API documentation is available at `http://localhost:8000/docs`.

Create and apply future migrations from the repository root with:

```powershell
alembic -c backend\alembic.ini revision --autogenerate -m "describe change"
alembic -c backend\alembic.ini upgrade head
```

## Frontend

In a second terminal, configure and start the Vite app:

```powershell
Copy-Item frontend\.env.example frontend\.env
Set-Location frontend
npm install
npm run dev
```

The frontend runs at `http://localhost:5173` and uses `VITE_API_BASE_URL` to reach the API. Keep the API running to see a successful connection status.

## Tests

Tests that access the database require a dedicated PostgreSQL database named `jobradar_test`. Create it in PostgreSQL/pgAdmin (do not point the test URL at your development database), then set its URL in the current PowerShell session:

```powershell
$env:JOBRADAR_TEST_DATABASE_URL = "postgresql+asyncpg://<user>:<password>@localhost:5432/jobradar_test"
Set-Location backend
python -m pytest tests
```

The test suite refuses to clear tables unless the configured database name is exactly `jobradar_test`. It applies Alembic migrations there and truncates only that test database's application tables between tests. Database-backed tests are skipped if `JOBRADAR_TEST_DATABASE_URL` is not set. Collection adapter tests use mocked HTTP responses and do not call external sites.
URL-encode special characters in the test database username or password.

To verify the frontend build:

```powershell
Set-Location frontend
npm run build
```
