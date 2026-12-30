import re
from collections.abc import Iterable

SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    "Spring Boot": ("spring boot", "springboot"),
    "Spring MVC": ("spring mvc",),
    "Spring Data JPA": ("spring data jpa",),
    "Hibernate": ("hibernate",),
    "PostgreSQL": ("postgresql", "postgres"),
    "MySQL": ("mysql",),
    "REST APIs": ("rest apis", "rest api", "restful apis", "restful api"),
    "Java": ("java",),
    "SQL": ("sql",),
    "MongoDB": ("mongodb", "mongo db"),
    "Express.js": ("express.js", "expressjs", "express js"),
    "React": ("react.js", "reactjs", "react"),
    "Node.js": ("node.js", "nodejs", "node js"),
    "JavaScript": ("javascript",),
    "TypeScript": ("typescript",),
    "Python": ("python",),
    "FastAPI": ("fastapi", "fast api"),
    "Django": ("django",),
    "Flask": ("flask",),
    "SQLAlchemy": ("sqlalchemy", "sql alchemy"),
    "GitHub": ("github",),
    "Git": ("git",),
    "Docker": ("docker",),
    "HTML": ("html5", "html"),
    "CSS": ("css3", "css"),
    "Linux": ("linux",),
    "AWS": ("amazon web services", "aws"),
}

_PATTERNS = {
    skill: tuple(
        re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)", re.IGNORECASE)
        for alias in aliases
    )
    for skill, aliases in SKILL_ALIASES.items()
}


def extract_skills(text: str, explicit_skills: Iterable[str] = ()) -> list[str]:
    evidence = " ".join([text, *explicit_skills]).casefold()
    return [
        skill
        for skill, patterns in _PATTERNS.items()
        if any(pattern.search(evidence) for pattern in patterns)
    ]