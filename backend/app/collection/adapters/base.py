from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar
from uuid import UUID

from pydantic import BaseModel

if TYPE_CHECKING:
    from app.collection.http import ReliableHTTPClient


@dataclass(frozen=True, slots=True)
class AdapterSource:
    id: UUID
    name: str
    source_type: str
    base_url: str
    enabled: bool
    configuration: dict[str, Any]


class RawRecordCandidate(BaseModel):
    external_id: Any = None
    raw_payload: Any


@dataclass(frozen=True, slots=True)
class FetchBatch:
    records: list[RawRecordCandidate]

    @property
    def fetched_count(self) -> int:
        return len(self.records)


class SourceAdapterError(Exception):
    pass


class SourceConfigurationError(SourceAdapterError):
    pass


class SourceResponseError(SourceAdapterError):
    pass


class JobSourceAdapter(ABC):
    source_type: ClassVar[str]

    @abstractmethod
    async def fetch(
        self, source: AdapterSource, http: ReliableHTTPClient
    ) -> FetchBatch:
        raise NotImplementedError
