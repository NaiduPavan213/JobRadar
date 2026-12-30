import asyncio
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlsplit

import httpx

from app.collection.adapters.base import (
    AdapterSource,
    SourceConfigurationError,
    SourceResponseError,
)
from app.collection.config import is_sensitive_name
from app.core.config import Settings

_RETRYABLE_STATUSES = {408, 425, 429, 500, 502, 503, 504}


class ReliableHTTPClient:
    def __init__(
        self,
        client: httpx.AsyncClient,
        settings: Settings,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._max_response_bytes = settings.collection_max_response_bytes
        self._max_retries = settings.collection_max_retries
        self._backoff_seconds = settings.collection_retry_backoff_seconds
        self._sleep = sleep
        self.retry_count = 0

    async def get(self, source: AdapterSource, headers: Mapping[str, str]) -> bytes:
        self._validate_url(source.base_url)
        for attempt in range(self._max_retries + 1):
            retry_delay: float | None = None
            try:
                async with self._client.stream(
                    "GET", source.base_url, headers=headers
                ) as response:
                    if response.status_code in _RETRYABLE_STATUSES:
                        if attempt == self._max_retries:
                            raise SourceResponseError(
                                f"Source returned retryable HTTP {response.status_code} "
                                "after the retry limit"
                            )
                        retry_delay = self._retry_delay(
                            response.headers.get("Retry-After"), attempt
                        )
                    elif not response.is_success:
                        raise SourceResponseError(
                            f"Source returned permanent HTTP {response.status_code}"
                        )
                    else:
                        self._check_content_length(response.headers.get("Content-Length"))
                        body = bytearray()
                        async for chunk in response.aiter_bytes():
                            if len(body) + len(chunk) > self._max_response_bytes:
                                raise SourceResponseError("Source response exceeded size limit")
                            body.extend(chunk)
                        return bytes(body)
            except httpx.RequestError as error:
                if attempt == self._max_retries:
                    raise SourceResponseError(
                        f"Source request failed after retries ({type(error).__name__})"
                    ) from error
                retry_delay = self._retry_delay(None, attempt)
            if retry_delay is not None:
                self.retry_count += 1
                await self._sleep(retry_delay)
        raise SourceResponseError("Source request did not produce a response")

    def _check_content_length(self, content_length: str | None) -> None:
        if content_length is None:
            return
        try:
            length = int(content_length)
        except ValueError as error:
            raise SourceResponseError("Source returned an invalid Content-Length") from error
        if length < 0 or length > self._max_response_bytes:
            raise SourceResponseError("Source response exceeded size limit")

    def _retry_delay(self, retry_after: str | None, attempt: int) -> float:
        if retry_after:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(retry_after)
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    pass
        return min(self._backoff_seconds * (2**attempt), 30.0)

    @staticmethod
    def _validate_url(url: str) -> None:
        try:
            parts = urlsplit(url)
            _ = parts.port
            has_credentials = parts.username is not None or parts.password is not None
            has_sensitive_query = any(
                is_sensitive_name(name)
                for name, _ in parse_qsl(parts.query, keep_blank_values=True)
            )
        except ValueError as error:
            raise SourceConfigurationError("Source URL is invalid") from error
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise SourceConfigurationError("Source URL must use HTTP or HTTPS")
        if has_credentials or has_sensitive_query:
            raise SourceConfigurationError(
                "Source credentials must be configured with environment-backed headers"
            )
