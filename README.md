# JobRadar

JobRadar is a modular monolith for job discovery and application tracking. Phase 3 adds configurable collection from permitted RSS/Atom feeds and JSON APIs; Phase 4 adds manual processing of stored raw jobs, including normalization, classification, deduplication, and explainable relevance scoring. It does not include job-platform scraping, AI matching, authentication, scheduling, or background workers.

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

The API includes `GET /api/health`, job search/detail/save, dashboard summary, application tracking, source listing, and collection-run trigger/history endpoints. No source URLs or credentials are preconfigured. Register a source in `job_sources` only after verifying that its RSS/Atom feed or JSON API permits your intended use. For example, replace the URL placeholder with a verified permitted feed URL in pgAdmin or `psql`:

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

Scoring uses the latest `user_preferences` record when present; otherwise it uses the built-in default profile. The score weights can be adjusted with `PROCESSING_WEIGHT_TECHNOLOGY`, `PROCESSING_WEIGHT_EXPERIENCE`, `PROCESSING_WEIGHT_ROLE`, `PROCESSING_WEIGHT_LOCATION`, and `PROCESSING_WEIGHT_FRESHNESS`. Processing is not scheduled and does not collect new records itself.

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
