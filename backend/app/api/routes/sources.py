from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.schemas.sources import JobSourceRead
from app.services.catalog import list_sources

router = APIRouter()


@router.get("/health", response_model=list[JobSourceRead])
async def get_source_health(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[JobSourceRead]:
    return await list_sources(session)


@router.get("", response_model=list[JobSourceRead])
async def get_sources(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[JobSourceRead]:
    return await list_sources(session)
