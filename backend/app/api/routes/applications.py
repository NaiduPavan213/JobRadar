from math import ceil
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.application import JobApplication
from app.schemas.applications import ApplicationCreate, ApplicationRead, ApplicationUpdate
from app.schemas.common import PaginatedResponse
from app.services import applications as application_service

router = APIRouter()


@router.get("", response_model=PaginatedResponse[ApplicationRead])
async def list_applications(
    session: Annotated[AsyncSession, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PaginatedResponse[ApplicationRead]:
    applications, total = await application_service.list_applications(
        session, page, page_size
    )
    return PaginatedResponse[ApplicationRead](
        items=applications,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=ceil(total / page_size),
    )


@router.post(
    "",
    response_model=ApplicationRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_application(
    application_in: ApplicationCreate,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> JobApplication:
    return await application_service.create_application(session, application_in)


@router.patch("/{application_id}", response_model=ApplicationRead)
async def update_application(
    application_id: UUID,
    application_in: ApplicationUpdate,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> JobApplication:
    return await application_service.update_application(
        session, application_id, application_in
    )
