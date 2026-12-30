from math import ceil
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.common import PaginatedResponse
from app.schemas.sources import CollectionRunRead
from app.services.catalog import list_collection_runs

router = APIRouter()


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
