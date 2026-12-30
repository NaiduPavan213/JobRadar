import os
import re
from functools import lru_cache
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.collection.adapters.base import SourceConfigurationError
from app.core.config import BACKEND_ROOT

_SENSITIVE_NAME_MARKERS = (
    "authorization",
    "token",
    "api_key",
    "apikey",
    "secret",
    "password",
    "credential",
    "signature",
    "access_key",
    "client_key",
    "private_key",
)
_ENVIRONMENT_VARIABLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@lru_cache
def _backend_dotenv_values() -> dict[str, str | None]:
    return dotenv_values(BACKEND_ROOT / ".env")


def is_sensitive_name(name: str) -> bool:
    normalized = name.lower().replace("-", "_")
    return any(marker in normalized for marker in _SENSITIVE_NAME_MARKERS)


class SourceRequestConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    headers: dict[str, str] = Field(default_factory=dict)
    header_env: dict[str, str] = Field(default_factory=dict)
    items_path: str | None = Field(default=None, min_length=1)
    external_id_field: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_headers(self) -> "SourceRequestConfiguration":
        if any(is_sensitive_name(name) for name in self.headers):
            raise ValueError("Sensitive request headers must use header_env")
        if any(
            not _ENVIRONMENT_VARIABLE.fullmatch(variable_name)
            for variable_name in self.header_env.values()
        ):
            raise ValueError("header_env values must be environment variable names")
        try:
            httpx.Headers(self.headers)
        except (TypeError, ValueError) as error:
            raise ValueError("headers contain an invalid HTTP header") from error
        return self


def parse_source_configuration(value: object) -> SourceRequestConfiguration:
    try:
        return SourceRequestConfiguration.model_validate(value)
    except ValidationError as error:
        raise SourceConfigurationError("Invalid source configuration") from error


def request_headers(configuration: SourceRequestConfiguration) -> dict[str, str]:
    headers = dict(configuration.headers)
    for header_name, variable_name in configuration.header_env.items():
        value = os.getenv(variable_name) or _backend_dotenv_values().get(variable_name)
        if not value:
            raise SourceConfigurationError(
                f"Required environment variable {variable_name} is not configured"
            )
        headers[header_name] = value
    try:
        return dict(httpx.Headers(headers).items())
    except (TypeError, ValueError) as error:
        raise SourceConfigurationError("Resolved request headers are invalid") from error


def source_configuration_for_response(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    safe: dict[str, Any] = {}
    for key in ("items_path", "external_id_field"):
        if isinstance(value.get(key), str):
            safe[key] = value[key]
    header_env = value.get("header_env")
    if isinstance(header_env, dict):
        safe["header_env"] = {
            name: variable
            for name, variable in header_env.items()
            if isinstance(name, str) and isinstance(variable, str)
        }
    headers = value.get("headers")
    if isinstance(headers, dict):
        safe["headers"] = {
            name: "REDACTED"
            for name in headers
            if isinstance(name, str)
        }
    return safe


def source_url_for_response(value: str) -> str:
    try:
        parts = urlsplit(value)
        hostname = parts.hostname or ""
        if ":" in hostname and not hostname.startswith("["):
            hostname = f"[{hostname}]"
        if parts.port:
            hostname = f"{hostname}:{parts.port}"
        query = urlencode(
            [
                (name, "REDACTED" if is_sensitive_name(name) else query_value)
                for name, query_value in parse_qsl(parts.query, keep_blank_values=True)
            ]
        )
        return urlunsplit((parts.scheme, hostname, parts.path, query, ""))
    except ValueError:
        return "[invalid URL]"
