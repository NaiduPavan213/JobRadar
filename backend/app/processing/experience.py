import re
from dataclasses import dataclass
from enum import StrEnum


class ExperienceCategory(StrEnum):
    FRESHER = "FRESHER"
    ZERO_TO_ONE = "ZERO_TO_ONE"
    ONE_TO_TWO = "ONE_TO_TWO"
    TWO_PLUS = "TWO_PLUS"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class ExperienceDetails:
    category: ExperienceCategory
    minimum: int | None
    maximum: int | None


_RANGE = re.compile(
    r"(?P<minimum>\d{1,2})\s*(?:-|–|—|to)\s*(?P<maximum>\d{1,2})\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_PLUS = re.compile(r"(?P<minimum>\d{1,2})\s*\+\s*(?:years?|yrs?)\b", re.IGNORECASE)
_MINIMUM = re.compile(
    r"(?:minimum|min\.?)\s*(?P<minimum>\d{1,2})\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_SINGLE = re.compile(
    r"(?P<minimum>\d{1,2})\s*(?:years?|yrs?)\s*(?:of\s+)?"
    r"(?:relevant\s+)?(?:work\s+)?experience\b",
    re.IGNORECASE,
)
_FRESHER = re.compile(
    r"\b(fresher|fresh graduate|recent graduate|entry[- ]level|graduate trainee)\b",
    re.IGNORECASE,
)
_NON_EXPERIENCE_CONTEXT = re.compile(
    r"\b(internship duration|duration of (?:the )?internship|notice period|posting age)\b",
    re.IGNORECASE,
)


def _has_experience_context(text: str, start: int, end: int) -> bool:
    context = text[max(0, start - 60) : min(len(text), end + 60)]
    return (
        bool(re.search(r"\bexperience\b", context, re.IGNORECASE))
        and not _NON_EXPERIENCE_CONTEXT.search(context)
    )


def classify_experience(
    title: str,
    description: str,
    explicit_minimum: int | None = None,
    explicit_maximum: int | None = None,
) -> ExperienceDetails:
    text = f"{title}\n{description}"
    minimum = explicit_minimum
    maximum = explicit_maximum

    if minimum is None and maximum is None:
        for pattern in (_RANGE, _PLUS, _MINIMUM, _SINGLE):
            match = pattern.search(text)
            if match and _has_experience_context(text, match.start(), match.end()):
                minimum = int(match.group("minimum"))
                maximum = (
                    int(match.group("maximum"))
                    if "maximum" in match.groupdict() and match.group("maximum")
                    else None
                )
                break

    if minimum is not None and not 0 <= minimum <= 80:
        minimum = None
    if maximum is not None and not 0 <= maximum <= 80:
        maximum = None
    if minimum is not None and maximum is not None and minimum > maximum:
        minimum = maximum = None

    if minimum is None and maximum is None and _FRESHER.search(text):
        return ExperienceDetails(ExperienceCategory.FRESHER, 0, 0)
    if minimum == 0 and maximum == 0:
        category = ExperienceCategory.FRESHER
    elif minimum == 0 and (maximum is None or maximum <= 2):
        category = ExperienceCategory.ZERO_TO_ONE
    elif minimum is not None and minimum >= 1 and maximum is not None and maximum <= 2:
        category = ExperienceCategory.ONE_TO_TWO
    elif (minimum is not None and minimum >= 2) or (
        maximum is not None and maximum >= 3
    ):
        category = ExperienceCategory.TWO_PLUS
    else:
        category = ExperienceCategory.UNKNOWN
    return ExperienceDetails(category, minimum, maximum)