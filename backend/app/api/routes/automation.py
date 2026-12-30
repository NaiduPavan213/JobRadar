from math import ceil
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.automation.scheduler import AutomationRuntime
from app.schemas.automation import (
    AutomationExecutionRead,
    AutomationHistoryResponse,
    AutomationPauseResponse,
    AutomationStatusRead,
    AutomationTriggerRequest,
    AutomationTriggerResponse,
)

router = APIRouter()


def get_automation_runtime(request: Request) -> AutomationRuntime:
    runtime = getattr(request.app.state, "automation_runtime", None)
    if runtime is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Automation runtime is not available",
        )
    return runtime


@router.get("/status", response_model=AutomationStatusRead)
async def get_automation_status(
    runtime: Annotated[AutomationRuntime, Depends(get_automation_runtime)],
) -> AutomationStatusRead:
    return AutomationStatusRead.model_validate(await runtime.status())


@router.get("/history", response_model=AutomationHistoryResponse)
async def get_automation_history(
    runtime: Annotated[AutomationRuntime, Depends(get_automation_runtime)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AutomationHistoryResponse:
    executions, total = await runtime.service.history(page, page_size)
    return AutomationHistoryResponse(
        items=[AutomationExecutionRead.model_validate(item) for item in executions],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=ceil(total / page_size),
    )


@router.post("/trigger", response_model=AutomationTriggerResponse)
async def trigger_automation(
    request: AutomationTriggerRequest | None = None,
    runtime: AutomationRuntime = Depends(get_automation_runtime),
) -> AutomationTriggerResponse:
    execution_type = request.execution_type if request is not None else "COLLECTION"
    source_id: UUID | None = request.source_id if request is not None else None
    collection, processing = await runtime.trigger(execution_type, source_id)
    return AutomationTriggerResponse(
        collection=(
            AutomationExecutionRead.model_validate(collection)
            if collection is not None
            else None
        ),
        processing=(
            AutomationExecutionRead.model_validate(processing)
            if processing is not None
            else None
        ),
    )


@router.post("/pause", response_model=AutomationPauseResponse)
async def pause_automation(
    runtime: Annotated[AutomationRuntime, Depends(get_automation_runtime)],
) -> AutomationPauseResponse:
    state = await runtime.pause()
    return AutomationPauseResponse(paused=state.paused, updated_at=state.updated_at)


@router.post("/resume", response_model=AutomationPauseResponse)
async def resume_automation(
    runtime: Annotated[AutomationRuntime, Depends(get_automation_runtime)],
) -> AutomationPauseResponse:
    state = await runtime.resume()
    return AutomationPauseResponse(paused=state.paused, updated_at=state.updated_at)
