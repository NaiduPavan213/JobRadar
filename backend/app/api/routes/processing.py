from math import ceil
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_db
from app.models.processing import ProcessingRun
from app.schemas.common import PaginatedResponse
from app.schemas.processing import ProcessingRunRead, ProcessingTriggerRequest
from app.processing.service import (
    ProcessingService,
    get_processing_run,
    list_processing_runs,
)

router = APIRouter()


def get_processing_service(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> ProcessingService:
    return ProcessingService(session, get_settings())


@router.post("/trigger", response_model=ProcessingRunRead)
async def trigger_processing(
    request: ProcessingTriggerRequest | None = None,
    service: ProcessingService = Depends(get_processing_service),
) -> ProcessingRun:
    return await service.process_pending(
        request.batch_size if request is not None else None
    )


@router.get("/runs", response_model=PaginatedResponse[ProcessingRunRead])
async def get_processing_runs(
    session: Annotated[AsyncSession, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PaginatedResponse[ProcessingRunRead]:
    runs, total = await list_processing_runs(session, page, page_size)
    return PaginatedResponse[ProcessingRunRead](
        items=runs,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=ceil(total / page_size),
    )


@router.get("/runs/{run_id}", response_model=ProcessingRunRead)
async def get_processing_run_detail(
    run_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> ProcessingRun:
    return await get_processing_run(session, run_id)