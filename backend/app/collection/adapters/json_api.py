import json
from collections.abc import Mapping
from typing import Any

from app.collection.adapters.base import (
    AdapterSource,
    FetchBatch,
    JobSourceAdapter,
    RawRecordCandidate,
    SourceResponseError,
)
from app.collection.config import parse_source_configuration, request_headers
from app.collection.http import ReliableHTTPClient


class JSONAPIAdapter(JobSourceAdapter):
    source_type = "json_api"

    async def fetch(self, source: AdapterSource, http: ReliableHTTPClient) -> FetchBatch:
        configuration = parse_source_configuration(source.configuration)
        body = await http.get(source, request_headers(configuration))
        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise SourceResponseError("JSON API returned malformed JSON") from error

        items = _value_at_path(payload, configuration.items_path)
        if not isinstance(items, list):
            raise SourceResponseError("Configured JSON item path must resolve to an array")

        records = []
        for item in items:
            external_id = None
            if configuration.external_id_field and isinstance(item, Mapping):
                external_id = _value_at_path(item, configuration.external_id_field)
            records.append(
                RawRecordCandidate(
                    external_id=_string_identifier(external_id),
                    raw_payload=item,
                )
            )
        return FetchBatch(records=records)


def _value_at_path(value: Any, path: str | None) -> Any:
    if path is None:
        return value
    current = value
    for segment in path.split("."):
        if not isinstance(current, Mapping) or segment not in current:
            raise SourceResponseError("Configured JSON path was not present in the response")
        current = current[segment]
    return current


def _string_identifier(value: Any) -> Any:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return value
