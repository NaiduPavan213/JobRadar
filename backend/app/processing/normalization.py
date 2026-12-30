import re
from collections.abc import Mapping
from datetime import date, datetime, time, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field


class NormalizationError(ValueError):
    pass


class NormalizedJobData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    company: str
    location: str
    work_mode: str | None = None
    employment_type: str | None = None
    experience_min: int | None = None
    experience_max: int | None = None
    experience_text: str = ""
    description: str = ""
    skills: list[str] = Field(default_factory=list)
    application_url: str | None = None
    canonical_url: str | None = None
    posted_at: datetime | None = None


class _PlainTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


_FIELD_NAMES = {
    "title": ("title", "job_title", "position", "role"),
    "company": ("company", "company_name", "employer", "organization"),
    "location": ("location", "job_location", "locations", "address"),
    "description": ("description", "summary", "content", "content_text"),
    "employment_type": ("employment_type", "employmentType", "job_type", "type"),
    "work_mode": ("work_mode", "workMode", "workplace_type", "remote"),
    "experience_min": ("experience_min", "min_experience", "minimum_experience"),
    "experience_max": ("experience_max", "max_experience", "maximum_experience"),
    "experience_text": (
        "experience",
        "experience_required",
        "experience_requirement",
        "requirements",
    ),
    "skills": ("skills", "skill", "technologies", "technology"),
    "application_url": (
        "application_url",
        "apply_url",
        "application_link",
        "url",
        "link",
    ),
    "canonical_url": ("canonical_url",),
    "posted_at": (
        "posted_at",
        "published_at",
        "published",
        "publication_date",
        "date_posted",
    ),
}

_TRACKING_PARAMETERS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "referrer",
}
_TITLE_CASE_ALIASES = {
    "api": "API",
    "aws": "AWS",
    "css": "CSS",
    "fastapi": "FastAPI",
    "get": "GET",
    "html": "HTML",
    "java": "Java",
    "javascript": "JavaScript",
    "mern": "MERN",
    "mysql": "MySQL",
    "node.js": "Node.js",
    "postgresql": "PostgreSQL",
    "python": "Python",
    "react": "React",
    "rest": "REST",
    "sde": "SDE",
    "sql": "SQL",
    "typescript": "TypeScript",
    "ui": "UI",
    "ux": "UX",
}


def _plain_text(value: Any) -> str | None:
    if isinstance(value, Mapping):
        for key in (
            "name",
            "value",
            "text",
            "label",
            "address",
            "addressLocality",
            "streetAddress",
        ):
            if key in value:
                result = _plain_text(value[key])
                if result:
                    return result
        return None
    if isinstance(value, (list, tuple)):
        parts = [part for item in value if (part := _plain_text(item))]
        return ", ".join(parts) or None
    if not isinstance(value, str):
        return None
    parser = _PlainTextParser()
    try:
        parser.feed(value)
        parser.close()
        text = " ".join(parser.parts)
    except (AssertionError, ValueError):
        text = value
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def _field(payload: Mapping[str, Any], field: str) -> Any:
    aliases = {alias.casefold() for alias in _FIELD_NAMES[field]}
    return next(
        (
            value
            for key, value in payload.items()
            if isinstance(key, str) and key.casefold() in aliases
        ),
        None,
    )


def normalize_title(value: Any) -> str | None:
    text = _plain_text(value)
    if not text:
        return None
    title = text.title()
    for alias, canonical in _TITLE_CASE_ALIASES.items():
        title = re.sub(rf"\b{re.escape(alias)}\b", canonical, title, flags=re.IGNORECASE)
    return title


def normalize_company(value: Any) -> str | None:
    return _plain_text(value)


def normalize_location(value: Any) -> str | None:
    return _plain_text(value)


def normalize_identity(value: str) -> str:
    return " ".join(value.casefold().split())


def normalize_work_mode(
    value: Any, location: str | None = None, description: str | None = None
) -> str | None:
    if isinstance(value, bool):
        return "remote" if value else None
    evidence = " ".join(
        part.casefold() for part in (_plain_text(value), location, description) if part
    )
    if re.search(r"\b(remote|work from home|wfh|work-from-home)\b", evidence):
        return "remote"
    if re.search(r"\b(hybrid|flexible workplace)\b", evidence):
        return "hybrid"
    if re.search(r"\b(on[- ]?site|onsite|in[- ]office|office based)\b", evidence):
        return "onsite"
    return None


def normalize_employment_type(value: Any, title: str) -> str | None:
    raw = _plain_text(value)
    evidence = f"{raw or ''} {title}".casefold()
    aliases = (
        ("internship", r"\b(intern(ship)?|interns)\b"),
        ("full-time", r"\b(full[- ]?time|permanent)\b"),
        ("part-time", r"\b(part[- ]?time)\b"),
        ("contract", r"\b(contract|contractor|freelance)\b"),
        ("temporary", r"\b(temporary|temp)\b"),
    )
    for normalized, pattern in aliases:
        if re.search(pattern, evidence):
            return normalized
    return raw.casefold() if raw else None


def normalize_url(value: Any) -> str | None:
    text = _plain_text(value)
    if not text or len(text) > 2048:
        return None
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return None
    if (
        parts.scheme.casefold() not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        return None
    hostname = parts.hostname.casefold()
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    netloc = hostname
    if port and not (
        (parts.scheme.casefold() == "http" and port == 80)
        or (parts.scheme.casefold() == "https" and port == 443)
    ):
        netloc = f"{netloc}:{port}"
    query = urlencode(
        [
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if not key.casefold().startswith("utm_")
            and key.casefold() not in _TRACKING_PARAMETERS
        ]
    )
    return urlunsplit((parts.scheme.casefold(), netloc, parts.path, query, ""))


def parse_posted_at(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, time.min)
    elif isinstance(value, str):
        candidate = value.strip()
        if not candidate:
            return None
        try:
            parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = parsedate_to_datetime(candidate)
            except (TypeError, ValueError, OverflowError):
                return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _experience_value(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and 0 <= value <= 80:
        return value
    if isinstance(value, str):
        match = re.fullmatch(r"\s*(\d{1,2})\s*(?:years?|yrs?)?\s*", value, re.IGNORECASE)
        if match:
            years = int(match.group(1))
            return years if years <= 80 else None
    return None


def normalize_job_payload(payload: Mapping[str, Any]) -> NormalizedJobData:
    title = normalize_title(_field(payload, "title"))
    company = normalize_company(_field(payload, "company"))
    location = normalize_location(_field(payload, "location"))
    missing = [
        label
        for label, value in (("title", title), ("company", company), ("location", location))
        if not value
    ]
    if missing:
        raise NormalizationError(f"Missing required job field(s): {', '.join(missing)}")

    description = _plain_text(_field(payload, "description")) or ""
    experience_text = _plain_text(_field(payload, "experience_text")) or ""
    skill_values = _field(payload, "skills")
    if isinstance(skill_values, str):
        skills = [skill_values]
    elif isinstance(skill_values, (list, tuple)):
        skills = [item for value in skill_values if (item := _plain_text(value))]
    else:
        skills = []

    application_url = normalize_url(_field(payload, "application_url"))
    canonical_url = normalize_url(_field(payload, "canonical_url")) or application_url
    return NormalizedJobData(
        title=title,
        company=company,
        location=location,
        work_mode=normalize_work_mode(
            _field(payload, "work_mode"), location, description
        ),
        employment_type=normalize_employment_type(
            _field(payload, "employment_type"), title
        ),
        experience_min=_experience_value(_field(payload, "experience_min")),
        experience_max=_experience_value(_field(payload, "experience_max")),
        experience_text=experience_text,
        description=description,
        skills=skills,
        application_url=application_url,
        canonical_url=canonical_url,
        posted_at=parse_posted_at(_field(payload, "posted_at")),
    )