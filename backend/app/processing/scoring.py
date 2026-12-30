from dataclasses import dataclass
from datetime import datetime, timezone

from app.processing.classification import JobCategory
from app.processing.experience import ExperienceCategory, ExperienceDetails
from app.processing.normalization import NormalizedJobData
from app.processing.preferences import PreferenceProfile


@dataclass(frozen=True, slots=True)
class ScoreWeights:
    technology: float = 30
    experience: float = 25
    role: float = 20
    location: float = 15
    freshness: float = 10

    def as_dict(self) -> dict[str, float]:
        return {
            "technology": self.technology,
            "experience": self.experience,
            "role": self.role,
            "location": self.location,
            "freshness": self.freshness,
        }


@dataclass(frozen=True, slots=True)
class ScoreResult:
    total: float
    breakdown: dict[str, float]
    reasons: list[str]


_INDIA_LOCATIONS = (
    "india",
    "bengaluru",
    "bangalore",
    "mumbai",
    "new delhi",
    "delhi",
    "gurugram",
    "gurgaon",
    "noida",
    "hyderabad",
    "pune",
    "chennai",
    "kolkata",
    "ahmedabad",
    "jaipur",
    "kochi",
    "coimbatore",
    "indore",
    "lucknow",
    "chandigarh",
)
_NON_INDIA_LOCATIONS = (
    "united states",
    "usa",
    "united kingdom",
    "canada",
    "australia",
    "germany",
    "france",
    "europe",
)


def score_job(
    job: NormalizedJobData,
    skills: list[str],
    category: JobCategory,
    experience: ExperienceDetails,
    profile: PreferenceProfile,
    weights: ScoreWeights = ScoreWeights(),
    now: datetime | None = None,
) -> ScoreResult:
    raw_weights = weights.as_dict()
    total_weight = sum(raw_weights.values())
    if total_weight <= 0:
        raise ValueError("At least one scoring weight must be positive")
    maxima = {
        name: weight * 100 / total_weight for name, weight in raw_weights.items()
    }

    skill_set = {skill.casefold() for skill in skills}
    if category in {JobCategory.JAVA_BACKEND, JobCategory.JAVA_FULL_STACK}:
        technology_factor, technology_reason = 1.0, "Java/Spring is the primary technology match."
    elif category in {
        JobCategory.MERN_FULL_STACK,
        JobCategory.PYTHON_BACKEND,
        JobCategory.PYTHON_FULL_STACK,
    }:
        technology_factor, technology_reason = (
            0.6,
            "Relevant MERN/Python experience is a strong secondary technology match.",
        )
    elif skill_set.intersection(skill.casefold() for skill in profile.skills):
        technology_factor, technology_reason = (
            1 / 3,
            "Relevant general technologies match the preference profile.",
        )
    else:
        technology_factor, technology_reason = 0.0, "No preferred technology was found."

    experience_factors = {
        ExperienceCategory.FRESHER: 1.0,
        ExperienceCategory.ZERO_TO_ONE: 0.96,
        ExperienceCategory.ONE_TO_TWO: 0.8,
        ExperienceCategory.TWO_PLUS: 0.15,
        ExperienceCategory.UNKNOWN: 0.55,
    }
    experience_factor = experience_factors[experience.category]
    if (
        profile.experience_max is not None
        and experience.minimum is not None
        and experience.minimum > profile.experience_max
    ):
        experience_factor = min(experience_factor, 0.15)
    experience_reason = {
        ExperienceCategory.FRESHER: "Explicit fresher/graduate requirement is a high-priority match.",
        ExperienceCategory.ZERO_TO_ONE: "Entry-level experience is a strong match.",
        ExperienceCategory.ONE_TO_TWO: "The experience range is compatible, with a small preference adjustment.",
        ExperienceCategory.TWO_PLUS: "The stated experience exceeds the fresher target.",
        ExperienceCategory.UNKNOWN: "Experience was not stated; it remains unknown.",
    }[experience.category]

    role_factors = {
        JobCategory.JAVA_BACKEND: 1.0,
        JobCategory.JAVA_FULL_STACK: 1.0,
        JobCategory.MERN_FULL_STACK: 0.88,
        JobCategory.PYTHON_BACKEND: 0.88,
        JobCategory.PYTHON_FULL_STACK: 0.85,
        JobCategory.BACKEND_DEVELOPMENT: 0.85,
        JobCategory.FULL_STACK_DEVELOPMENT: 0.8,
        JobCategory.SOFTWARE_ENGINEERING: 0.78,
        JobCategory.GRADUATE_ENGINEER_TRAINEE: 0.9,
        JobCategory.INTERNSHIP: 0.78,
        JobCategory.OTHER: 0.3,
    }
    title = job.title.casefold()
    if any(role.casefold() in title for role in profile.preferred_roles):
        role_factor = min(1.0, role_factors[category] + 0.1)
        role_reason = "The job title matches a preferred role."
    else:
        role_factor = role_factors[category]
        role_reason = f"Role relevance is based on the {category.value} classification."

    location_text = (job.location or "").casefold()
    if job.work_mode == "remote" and profile.remote_preferred:
        location_factor, location_reason = 1.0, "Remote work matches the location preference."
    elif any(
        token.casefold() in location_text
        for token in (*_INDIA_LOCATIONS, *profile.preferred_locations)
    ):
        location_factor, location_reason = (
            1.0,
            "The location is within the India-wide preference.",
        )
    elif not location_text:
        location_factor, location_reason = (
            0.55,
            "Location is missing; it was not inferred.",
        )
    elif any(token in location_text for token in _NON_INDIA_LOCATIONS):
        location_factor, location_reason = (
            0.25,
            "The stated location is outside the India-wide preference.",
        )
    else:
        location_factor, location_reason = (
            0.7,
            "Location is unspecified geographically; the opportunity remains eligible.",
        )

    if job.posted_at is None:
        freshness_factor = 0.5
        freshness_reason = "Posting date is unknown; discovery time was not substituted."
    else:
        current_time = now or datetime.now(timezone.utc)
        posted_at = job.posted_at
        if posted_at.tzinfo is None:
            posted_at = posted_at.replace(tzinfo=timezone.utc)
        age_days = max(0.0, (current_time - posted_at).total_seconds() / 86400)
        freshness_factor = (
            1.0
            if age_days <= 3
            else 0.8
            if age_days <= 7
            else 0.6
            if age_days <= 14
            else 0.3
            if age_days <= 30
            else 0.1
        )
        freshness_reason = f"Posting age is approximately {int(age_days)} day(s)."

    factors = {
        "technology": (technology_factor, technology_reason),
        "experience": (experience_factor, experience_reason),
        "role": (role_factor, role_reason),
        "location": (location_factor, location_reason),
        "freshness": (freshness_factor, freshness_reason),
    }
    breakdown = {
        name: round(maxima[name] * factor, 2)
        for name, (factor, _) in factors.items()
    }
    raw_total = sum(maxima[name] * factor for name, (factor, _) in factors.items())
    breakdown["freshness"] = round(
        max(
            0.0,
            min(
                maxima["freshness"],
                raw_total
                - sum(
                    breakdown[name]
                    for name in ("technology", "experience", "role", "location")
                ),
            ),
        ),
        2,
    )
    total = round(sum(breakdown.values()), 2)
    reasons = [reason for _, reason in factors.values()]
    return ScoreResult(total=total, breakdown=breakdown, reasons=reasons)