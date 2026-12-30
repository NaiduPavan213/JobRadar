import asyncio

import httpx
import pytest

from app.collection.adapters.base import (
    AdapterSource,
    SourceConfigurationError,
    SourceResponseError,
)
from app.collection.adapters.json_api import JSONAPIAdapter
from app.collection.adapters.registry import (
    DisabledSourceError,
    JobSourceRegistry,
    UnsupportedSourceTypeError,
)
from app.collection.adapters.rss import RSSAtomAdapter
from app.collection.config import (
    parse_source_configuration,
    request_headers,
    source_configuration_for_response,
    source_url_for_response,
)
from app.collection.http import ReliableHTTPClient
from app.core.config import Settings

SOURCE_ID = "8e29b3a7-4ab2-48e0-b793-7957dc8992f4"
SOURCE_URL = "https://feeds.example.org/jobs"


def _source(source_type: str, configuration: dict | None = None) -> AdapterSource:
    from uuid import UUID

    return AdapterSource(
        id=UUID(SOURCE_ID),
        name="Test source",
        source_type=source_type,
        base_url=SOURCE_URL,
        enabled=True,
        configuration=configuration or {},
    )


async def _fetch(adapter, source, response_handler):
    settings = Settings(
        collection_max_retries=0,
        collection_max_response_bytes=1024,
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(response_handler)
    ) as client:
        return await adapter.fetch(source, ReliableHTTPClient(client, settings))


def test_rss_adapter_parses_entries_and_preserves_payload():
    body = b"""<?xml version="1.0"?>
    <rss version="2.0"><channel><title>Jobs</title>
      <item><guid>job-1</guid><title>Engineer</title><link>https://example.org/1</link></item>
    </channel></rss>"""

    batch = asyncio.run(
        _fetch(
            RSSAtomAdapter(),
            _source("rss"),
            lambda request: httpx.Response(200, content=body, request=request),
        )
    )

    assert batch.fetched_count == 1
    assert batch.records[0].external_id == "job-1"
    assert batch.records[0].raw_payload["title"] == "Engineer"


def test_rss_adapter_accepts_empty_feed_and_rejects_malformed_feed():
    async def check():
        empty = await _fetch(
            RSSAtomAdapter(),
            _source("rss"),
            lambda request: httpx.Response(
                200,
                content=b"<rss version='2.0'><channel><title>Empty</title></channel></rss>",
                request=request,
            ),
        )
        assert empty.records == []

        with pytest.raises(SourceResponseError, match="malformed"):
            await _fetch(
                RSSAtomAdapter(),
                _source("rss"),
                lambda request: httpx.Response(200, content=b"<rss><item>", request=request),
            )

    asyncio.run(check())


def test_json_adapter_parses_nested_items_and_empty_array():
    async def check():
        response = b'{"data":{"jobs":[{"id":7,"title":"Engineer"}]}}'
        batch = await _fetch(
            JSONAPIAdapter(),
            _source(
                "json_api",
                {"items_path": "data.jobs", "external_id_field": "id"},
            ),
            lambda request: httpx.Response(200, content=response, request=request),
        )
        assert batch.records[0].external_id == "7"
        assert batch.records[0].raw_payload == {"id": 7, "title": "Engineer"}

        empty = await _fetch(
            JSONAPIAdapter(),
            _source("json_api"),
            lambda request: httpx.Response(200, content=b"[]", request=request),
        )
        assert empty.records == []

    asyncio.run(check())


def test_json_adapter_rejects_malformed_json_and_missing_configured_path():
    async def check():
        with pytest.raises(SourceResponseError, match="malformed JSON"):
            await _fetch(
                JSONAPIAdapter(),
                _source("json_api"),
                lambda request: httpx.Response(200, content=b"{broken", request=request),
            )

        with pytest.raises(SourceResponseError, match="path"):
            await _fetch(
                JSONAPIAdapter(),
                _source("json_api", {"items_path": "data.jobs"}),
                lambda request: httpx.Response(200, content=b'{"data":{}}', request=request),
            )

    asyncio.run(check())


def test_http_client_retries_retry_after_and_network_timeouts():
    async def check():
        attempts = 0
        delays = []

        async def handler(request):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return httpx.Response(
                    429,
                    headers={"Retry-After": "2"},
                    request=request,
                )
            return httpx.Response(200, content=b"ok", request=request)

        async def record_sleep(delay):
            delays.append(delay)

        settings = Settings(
            collection_max_retries=2,
            collection_max_response_bytes=1024,
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            reliable = ReliableHTTPClient(client, settings, sleep=record_sleep)
            assert await reliable.get(_source("rss"), {}) == b"ok"
            assert reliable.retry_count == 1
        assert attempts == 2
        assert delays == [2.0]

        attempts = 0

        async def timeout_once(request):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise httpx.ReadTimeout("read timeout", request=request)
            return httpx.Response(200, content=b"ok", request=request)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(timeout_once)
        ) as client:
            reliable = ReliableHTTPClient(client, settings, sleep=record_sleep)
            assert await reliable.get(_source("rss"), {}) == b"ok"
            assert reliable.retry_count == 1
        assert attempts == 2

    asyncio.run(check())


def test_http_client_does_not_retry_permanent_errors_or_oversized_responses():
    async def check():
        attempts = 0

        async def not_found(request):
            nonlocal attempts
            attempts += 1
            return httpx.Response(404, request=request)

        settings = Settings(
            collection_max_retries=3,
            collection_max_response_bytes=1024,
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(not_found)
        ) as client:
            with pytest.raises(SourceResponseError, match="permanent HTTP 404"):
                await ReliableHTTPClient(client, settings).get(_source("rss"), {})
        assert attempts == 1

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, content=b"x" * 1025, request=request
                )
            )
        ) as client:
            with pytest.raises(SourceResponseError, match="size limit"):
                await ReliableHTTPClient(client, settings).get(_source("rss"), {})

    asyncio.run(check())


def test_registry_rejects_disabled_and_unsupported_source_types():
    source = _source("json_api")
    disabled = AdapterSource(
        id=source.id,
        name=source.name,
        source_type=source.source_type,
        base_url=source.base_url,
        enabled=False,
        configuration={},
    )
    registry = JobSourceRegistry((JSONAPIAdapter(),))

    with pytest.raises(DisabledSourceError):
        registry.resolve(source.id, {source.id: disabled})

    unknown = _source("unsupported")
    with pytest.raises(UnsupportedSourceTypeError):
        registry.resolve(unknown.id, {unknown.id: unknown})


def test_source_configuration_resolves_environment_headers_and_redacts_secrets(
    monkeypatch,
):
    monkeypatch.setenv("JOBRADAR_TEST_TOKEN", "private-token")
    configuration = parse_source_configuration(
        {"header_env": {"Authorization": "JOBRADAR_TEST_TOKEN"}}
    )

    assert request_headers(configuration) == {"authorization": "private-token"}
    assert source_configuration_for_response(
        {
            "headers": {"X-Custom-Credential": "private-token"},
            "header_env": {"Authorization": "JOBRADAR_TEST_TOKEN"},
        }
    ) == {
        "headers": {"X-Custom-Credential": "REDACTED"},
        "header_env": {"Authorization": "JOBRADAR_TEST_TOKEN"},
    }
    assert source_url_for_response(
        "https://user:password@example.org/jobs?access_key=private-token#fragment"
    ) == "https://example.org/jobs?access_key=REDACTED"

    with pytest.raises(SourceConfigurationError, match="Invalid source configuration"):
        parse_source_configuration({"headers": {"Authorization": "private-token"}})
