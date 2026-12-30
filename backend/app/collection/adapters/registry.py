from collections.abc import Iterable, Mapping
from uuid import UUID

from app.collection.adapters.base import (
    AdapterSource,
    JobSourceAdapter,
    SourceAdapterError,
    SourceConfigurationError,
)


class DisabledSourceError(SourceAdapterError):
    pass


class UnsupportedSourceTypeError(SourceAdapterError):
    pass


class JobSourceRegistry:
    def __init__(self, adapters: Iterable[JobSourceAdapter] = ()) -> None:
        self._adapters: dict[str, JobSourceAdapter] = {}
        for adapter in adapters:
            self.register(adapter)

    def register(self, adapter: JobSourceAdapter) -> None:
        source_type = adapter.source_type
        if not source_type or source_type in self._adapters:
            raise ValueError(f"Source adapter type is empty or already registered: {source_type}")
        self._adapters[source_type] = adapter

    def resolve(
        self,
        source_id: UUID,
        sources_by_id: Mapping[UUID, AdapterSource],
    ) -> JobSourceAdapter:
        source = sources_by_id.get(source_id)
        if source is None:
            raise SourceConfigurationError("Source does not exist")
        if not source.enabled:
            raise DisabledSourceError("Source is disabled")
        adapter = self._adapters.get(source.source_type)
        if adapter is None:
            raise UnsupportedSourceTypeError(
                f"Unsupported source type: {source.source_type}"
            )
        return adapter

    @property
    def supported_source_types(self) -> tuple[str, ...]:
        return tuple(sorted(self._adapters))
