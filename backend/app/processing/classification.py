import re
from dataclasses import dataclass
from enum import StrEnum
from collections.abc import Iterable


class JobCategory(StrEnum):
    JAVA_BACKEND = "JAVA_BACKEND"
    JAVA_FULL_STACK = "JAVA_FULL_STACK"
    MERN_FULL_STACK = "MERN_FULL_STACK"
    PYTHON_BACKEND = "PYTHON_BACKEND"
    PYTHON_FULL_STACK = "PYTHON_FULL_STACK"
    BACKEND_DEVELOPMENT = "BACKEND_DEVELOPMENT"
    FULL_STACK_DEVELOPMENT = "FULL_STACK_DEVELOPMENT"
    SOFTWARE_ENGINEERING = "SOFTWARE_ENGINEERING"
    GRADUATE_ENGINEER_TRAINEE = "GRADUATE_ENGINEER_TRAINEE"
    INTERNSHIP = "INTERNSHIP"
    OTHER = "OTHER"


@dataclass(frozen=True, slots=True)
class JobClassification:
    primary_category: JobCategory
    secondary_tags: list[str]


def classify_job(
    title: str, description: str, skills: Iterable[str]
) -> JobClassification:
    title_text = title.casefold()
    evidence = f"{title} {description}".casefold()
    skill_set = {skill.casefold() for skill in skills}

    def has_skill(*names: str) -> bool:
        return any(name.casefold() in skill_set for name in names)

    has_frontend = (
        has_skill("React", "JavaScript", "TypeScript", "HTML", "CSS")
        or bool(re.search(r"\b(front[- ]end|full[- ]stack)\b", title_text))
    )
    has_java = has_skill("Java")
    has_java_backend = has_skill(
        "Spring Boot", "Spring MVC", "Spring Data JPA", "Hibernate", "REST APIs"
    ) or bool(re.search(r"\b(back[- ]end|server[- ]side)\b", evidence))
    python_backend = has_skill("FastAPI", "Django", "Flask", "SQLAlchemy") or bool(
        re.search(r"\b(back[- ]end|server[- ]side)\b", evidence)
    )

    if re.search(r"\b(intern(ship)?|interns)\b", title_text):
        category = JobCategory.INTERNSHIP
    elif re.search(
        r"\b(graduate engineer trainee|graduate trainee|engineering trainee)\b",
        title_text,
    ):
        category = JobCategory.GRADUATE_ENGINEER_TRAINEE
    elif has_java and has_frontend:
        category = JobCategory.JAVA_FULL_STACK
    elif has_java and has_java_backend:
        category = JobCategory.JAVA_BACKEND
    elif (
        "mern" in title_text
        or (
            has_skill("MongoDB")
            and has_skill("Express.js")
            and has_skill("React")
            and has_skill("Node.js")
        )
        or (
            has_skill("MongoDB", "Express.js")
            and has_skill("React", "Node.js")
            and sum(
                has_skill(skill)
                for skill in ("MongoDB", "Express.js", "React", "Node.js")
            )
            >= 3
        )
    ):
        category = JobCategory.MERN_FULL_STACK
    elif has_skill("Python") and has_frontend:
        category = JobCategory.PYTHON_FULL_STACK
    elif has_skill("Python") and python_backend:
        category = JobCategory.PYTHON_BACKEND
    elif re.search(r"\b(full[- ]stack)\b", evidence):
        category = JobCategory.FULL_STACK_DEVELOPMENT
    elif re.search(r"\b(back[- ]end|server[- ]side)\b", evidence):
        category = JobCategory.BACKEND_DEVELOPMENT
    elif re.search(
        r"\b(software engineer|software developer|application developer)\b",
        title_text,
    ):
        category = JobCategory.SOFTWARE_ENGINEERING
    else:
        category = JobCategory.OTHER

    tags: list[str] = []
    if has_java:
        tags.append("JAVA")
    if any(has_skill(name) for name in ("MongoDB", "Express.js", "React", "Node.js")):
        tags.append("MERN_TECHNOLOGY")
    if has_skill("Python"):
        tags.append("PYTHON")
    if has_frontend:
        tags.append("FRONTEND")
    if has_java_backend or python_backend:
        tags.append("BACKEND")
    if category in {
        JobCategory.JAVA_FULL_STACK,
        JobCategory.MERN_FULL_STACK,
        JobCategory.PYTHON_FULL_STACK,
        JobCategory.FULL_STACK_DEVELOPMENT,
    }:
        tags.append("FULL_STACK")
    return JobClassification(category, list(dict.fromkeys(tags)))