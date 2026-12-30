import math
import time
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import feedparser

from app.collection.adapters.base import (
    AdapterSource,
    FetchBatch,
    JobSourceAdapter,
    RawRecordCandidate,
    SourceResponseError,
)
from app.collection.config import parse_source_configuration, request_headers
from app.collection.http import ReliableHTTPClient


class RSSAtomAdapter(JobSourceAdapter):
    source_type = "rss"

    async def fetch(self, source: AdapterSource, http: ReliableHTTPClient) -> FetchBatch:
        configuration = parse_source_configuration(source.configuration)
        body = await http.get(source, request_headers(configuration))
        parsed = feedparser.parse(body)
        if parsed.bozo:
            raise SourceResponseError("RSS/Atom response is malformed")

        records = []
        for entry in parsed.entries:
            external_id = entry.get("id") or entry.get("guid")
            records.append(
                RawRecordCandidate(
                    external_id=_string_identifier(external_id),
                    raw_payload=_json_compatible(entry),
                )
            )
        return FetchBatch(records=records)


def _string_identifier(value: Any) -> Any:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return value


def _json_compatible(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, time.struct_time):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", value)
    if isinstance(value, Mapping):
        return {str(key): _json_compatible(nested) for key, nested in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_compatible(nested) for nested in value]
    return str(value)
