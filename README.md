# JobRadar

JobRadar is a modular monolith for job discovery and application tracking. Phase 2 adds the initial PostgreSQL schema and read/tracking APIs. It does not include job scraping, AI matching, authentication, or background workers.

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

The API includes `GET /api/health`, job search/detail/save, dashboard summary, application tracking, source listing, and paginated collection-run history. Jobs and sources are not created by an API in this phase, and no collection is run. Create and apply future migrations from the repository root with:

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

The test suite refuses to clear tables unless the configured database name is exactly `jobradar_test`. It applies Alembic migrations there and truncates only that test database's application tables between tests. Database-backed tests are skipped if `JOBRADAR_TEST_DATABASE_URL` is not set.
URL-encode special characters in the test database username or password.

To verify the frontend build:

```powershell
Set-Location frontend
npm run build
```
