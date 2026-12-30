from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.catalog import JobSource
from app.schemas.sources import JobSourceRead
from app.services.catalog import list_sources

router = APIRouter()


@router.get("", response_model=list[JobSourceRead])
async def get_sources(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[JobSource]:
    return await list_sources(session)
