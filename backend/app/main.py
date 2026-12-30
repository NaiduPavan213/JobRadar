from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.api.routes.applications import router as applications_router
from app.api.routes.automation import router as automation_router
from app.api.routes.collection import router as collection_router
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes.health import router as health_router
from app.api.routes.jobs import router as jobs_router
from app.api.routes.processing import router as processing_router
from app.api.routes.sources import router as sources_router
from app.core.config import get_settings
from app.automation.scheduler import AutomationRuntime
from app.db.session import AsyncSessionLocal, engine

logger = logging.getLogger(__name__)
settings = get_settings()

@asynccontextmanager
async def lifespan(app: FastAPI):
    runtime = AutomationRuntime(engine, AsyncSessionLocal, settings)
    app.state.automation_runtime = runtime
    if settings.automation_enabled:
        runtime.start()
    try:
        yield
    finally:
        await runtime.shutdown()
        await engine.dispose()


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)
app.include_router(health_router, prefix="/api")
app.include_router(jobs_router, prefix="/api/jobs", tags=["jobs"])
app.include_router(dashboard_router, prefix="/api/dashboard", tags=["dashboard"])
app.include_router(applications_router, prefix="/api/applications", tags=["applications"])
app.include_router(sources_router, prefix="/api/sources", tags=["sources"])
app.include_router(collection_router, prefix="/api/collection", tags=["collection"])
app.include_router(processing_router, prefix="/api/processing", tags=["processing"])
app.include_router(automation_router, prefix="/api/automation", tags=["automation"])


@app.exception_handler(IntegrityError)
async def handle_integrity_error(_, error: IntegrityError) -> JSONResponse:
    logger.warning("Database constraint violation (%s)", type(error).__name__)
    return JSONResponse(
        status_code=409,
        content={"detail": "Request conflicts with existing data"},
    )


@app.exception_handler(SQLAlchemyError)
async def handle_database_error(_, error: SQLAlchemyError) -> JSONResponse:
    logger.error("Database operation failed (%s)", type(error).__name__)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database operation failed"},
    )
