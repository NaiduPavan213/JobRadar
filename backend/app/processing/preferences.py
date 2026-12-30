from dataclasses import dataclass
from typing import Protocol


class PreferenceRecord(Protocol):
    preferred_roles: list[str]
    skills: list[str]
    preferred_locations: list[str]
    experience_min: int | None
    experience_max: int | None
    remote_preferred: bool


@dataclass(frozen=True, slots=True)
class PreferenceProfile:
    preferred_roles: tuple[str, ...]
    skills: tuple[str, ...]
    preferred_locations: tuple[str, ...]
    experience_min: int | None
    experience_max: int | None
    remote_preferred: bool


DEFAULT_PROFILE = PreferenceProfile(
    preferred_roles=(
        "Java Developer",
        "Junior Java Developer",
        "Backend Developer",
        "Spring Boot Developer",
        "Java Full Stack Developer",
        "Software Engineer",
        "Software Engineer I",
        "Associate Software Engineer",
        "Graduate Engineer Trainee",
        "Software Development Engineer",
        "Application Developer",
        "MERN Stack Developer",
        "Python Developer",
        "Python Backend Developer",
        "Python Full Stack Developer",
        "Software Development Internship",
    ),
    skills=(
        "Java",
        "Spring Boot",
        "Spring MVC",
        "Spring Data JPA",
        "Hibernate",
        "SQL",
        "PostgreSQL",
        "MySQL",
        "REST APIs",
        "MongoDB",
        "Express.js",
        "React",
        "Node.js",
        "Python",
        "FastAPI",
        "Django",
        "Flask",
        "SQLAlchemy",
        "JavaScript",
        "TypeScript",
        "Git",
        "GitHub",
        "Docker",
        "HTML",
        "CSS",
        "Linux",
        "AWS",
    ),
    preferred_locations=("India", "Remote"),
    experience_min=0,
    experience_max=2,
    remote_preferred=True,
)


def profile_from_preference(record: PreferenceRecord | None) -> PreferenceProfile:
    if record is None:
        return DEFAULT_PROFILE
    return PreferenceProfile(
        preferred_roles=tuple(record.preferred_roles or DEFAULT_PROFILE.preferred_roles),
        skills=tuple(record.skills or DEFAULT_PROFILE.skills),
        preferred_locations=tuple(
            record.preferred_locations or DEFAULT_PROFILE.preferred_locations
        ),
        experience_min=(
            record.experience_min
            if record.experience_min is not None
            else DEFAULT_PROFILE.experience_min
        ),
        experience_max=(
            record.experience_max
            if record.experience_max is not None
            else DEFAULT_PROFILE.experience_max
        ),
        remote_preferred=record.remote_preferred,
    )