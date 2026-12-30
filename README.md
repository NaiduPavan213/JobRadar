# JobRadar

JobRadar is a modular monolith for job discovery and application tracking. Phase 1 provides the project foundation only; it does not include job listings, job collection, AI features, or authentication.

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

Start the API from the repository root:

```powershell
uvicorn app.main:app --app-dir backend --reload
```

The health endpoint is available at `http://localhost:8000/api/health`. Create future migrations from the repository root with:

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

With the backend virtual environment active, run:

```powershell
Set-Location backend
python -m pytest tests
```

To verify the frontend build:

```powershell
Set-Location frontend
npm run build
```
