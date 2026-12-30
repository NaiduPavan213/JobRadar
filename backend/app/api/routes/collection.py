from math import ceil
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.collection.adapters.json_api import JSONAPIAdapter
from app.collection.adapters.registry import JobSourceRegistry
from app.collection.adapters.rss import RSSAtomAdapter
from app.collection.service import CollectionService
from app.core.config import get_settings
from app.db.session import get_db
from app.models.catalog import CollectionRun
from app.schemas.common import PaginatedResponse
from app.schemas.sources import (
    CollectionRunRead,
    CollectionTriggerRequest,
    CollectionTriggerResponse,
)
from app.services.catalog import get_collection_run, list_collection_runs

router = APIRouter()


def get_job_source_registry() -> JobSourceRegistry:
    return JobSourceRegistry((RSSAtomAdapter(), JSONAPIAdapter()))


def get_collection_service(
    session: Annotated[AsyncSession, Depends(get_db)],
    registry: Annotated[JobSourceRegistry, Depends(get_job_source_registry)],
) -> CollectionService:
    return CollectionService(session, registry, get_settings())


@router.post("/trigger", response_model=CollectionTriggerResponse)
async def trigger_collection(
    request: CollectionTriggerRequest | None = None,
    service: CollectionService = Depends(get_collection_service),
) -> CollectionTriggerResponse:
    runs = await service.collect(request.source_id if request is not None else None)
    return CollectionTriggerResponse(
        runs=[CollectionRunRead.model_validate(run) for run in runs]
    )


@router.get("/runs", response_model=PaginatedResponse[CollectionRunRead])
async def get_collection_runs(
    session: Annotated[AsyncSession, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PaginatedResponse[CollectionRunRead]:
    runs, total = await list_collection_runs(session, page, page_size)
    return PaginatedResponse[CollectionRunRead](
        items=runs,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=ceil(total / page_size),
    )


@router.get("/runs/{run_id}", response_model=CollectionRunRead)
async def get_collection_run_detail(
    run_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> CollectionRun:
    return await get_collection_run(session, run_id)
