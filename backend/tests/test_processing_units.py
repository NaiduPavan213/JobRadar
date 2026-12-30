from datetime import datetime, timedelta, timezone

import pytest

from app.processing.classification import JobCategory, classify_job
from app.processing.experience import (
    ExperienceCategory,
    classify_experience,
)
from app.processing.normalization import (
    NormalizationError,
    NormalizedJobData,
    normalize_job_payload,
    normalize_url,
)
from app.processing.preferences import DEFAULT_PROFILE
from app.processing.scoring import ScoreWeights, score_job
from app.processing.skills import extract_skills


def test_normalization_handles_case_whitespace_html_and_missing_values():
    job = normalize_job_payload(
        {
            "job_title": "  SENIOR   JAVA developer ",
            "company_name": "  Acme   Systems  ",
            "location": [{"name": "Bengaluru"}, {"name": "India"}],
            "description": "<p>Build <b>Spring Boot</b> services.</p>",
            "workMode": "Hybrid",
            "employment_type": "Full Time",
            "application_url": "https://Jobs.example/apply?utm_source=feed&id=7",
            "posted_at": "2026-12-29T10:00:00Z",
        }
    )

    assert job.title == "Senior Java Developer"
    assert job.company == "Acme Systems"
    assert job.location == "Bengaluru, India"
    assert job.description == "Build Spring Boot services."
    assert job.work_mode == "hybrid"
    assert job.employment_type == "full-time"
    assert job.application_url == "https://jobs.example/apply?id=7"
    assert job.canonical_url == job.application_url
    assert job.posted_at == datetime(2026, 12, 29, 10, tzinfo=timezone.utc)

    with pytest.raises(NormalizationError, match="company"):
        normalize_job_payload({"title": "Developer", "location": "India"})
    assert normalize_url("javascript:alert(1)") is None
    assert normalize_url("not a URL") is None


def test_skill_extraction_supports_aliases_and_word_boundaries():
    skills = extract_skills(
        "SpringBoot, Spring Data JPA, Postgres, NodeJS, React.js, Fast API, "
        "TypeScript, GitHub, and HTML5"
    )
    assert skills == [
        "Spring Boot",
        "Spring Data JPA",
        "PostgreSQL",
        "React",
        "Node.js",
        "TypeScript",
        "FastAPI",
        "GitHub",
        "HTML",
    ]
    assert extract_skills("JavaScript and reactive systems") == ["JavaScript"]


@pytest.mark.parametrize(
    ("title", "description", "skills", "expected"),
    [
        (
            "Java Backend Developer",
            "Build Spring Boot APIs",
            ["Java", "Spring Boot"],
            JobCategory.JAVA_BACKEND,
        ),
        (
            "Java Backend Developer",
            "Build Spring Boot services and React UI",
            ["Java", "Spring Boot", "React"],
            JobCategory.JAVA_FULL_STACK,
        ),
        (
            "MERN Stack Developer",
            "Build full stack services",
            ["MongoDB", "Express.js", "React", "Node.js"],
            JobCategory.MERN_FULL_STACK,
        ),
        (
            "Python Developer",
            "Develop APIs using Django",
            ["Python", "Django"],
            JobCategory.PYTHON_BACKEND,
        ),
        (
            "Python Full Stack Developer",
            "Use FastAPI and React",
            ["Python", "FastAPI", "React"],
            JobCategory.PYTHON_FULL_STACK,
        ),
        (
            "Software Engineer I",
            "Build reliable services",
            [],
            JobCategory.SOFTWARE_ENGINEERING,
        ),
        (
            "Graduate Engineer Trainee",
            "Entry level engineering position",
            [],
            JobCategory.GRADUATE_ENGINEER_TRAINEE,
        ),
        (
            "Software Development Intern",
            "Learn software engineering",
            [],
            JobCategory.INTERNSHIP,
        ),
    ],
)
def test_job_category_classification(
    title, description, skills, expected
):
    assert classify_job(title, description, skills).primary_category == expected


def test_mern_classification_requires_a_meaningful_stack():
    assert (
        classify_job(
            "Frontend Developer",
            "Work with React and Node.js",
            ["React", "Node.js"],
        ).primary_category
        != JobCategory.MERN_FULL_STACK
    )


@pytest.mark.parametrize(
    ("title", "description", "expected_category", "expected_range"),
    [
        ("Fresher Java Developer", "", ExperienceCategory.FRESHER, (0, 0)),
        ("Developer", "0-2 years of experience", ExperienceCategory.ZERO_TO_ONE, (0, 2)),
        ("Developer", "1 to 2 years experience", ExperienceCategory.ONE_TO_TWO, (1, 2)),
        ("Developer", "3-5 years of work experience", ExperienceCategory.TWO_PLUS, (3, 5)),
        ("Developer", "3 years of experience required", ExperienceCategory.TWO_PLUS, (3, None)),
        ("Junior Developer", "", ExperienceCategory.UNKNOWN, (None, None)),
        (
            "Intern",
            "Internship duration: 6 months",
            ExperienceCategory.UNKNOWN,
            (None, None),
        ),
    ],
)
def test_experience_extraction_and_classification(
    title, description, expected_category, expected_range
):
    result = classify_experience(title, description)
    assert result.category == expected_category
    assert (result.minimum, result.maximum) == expected_range


def _score_job(payload: dict, category: JobCategory, skills: list[str]):
    job = normalize_job_payload(payload)
    experience = classify_experience(
        job.title, job.description, job.experience_min, job.experience_max
    )
    return score_job(job, skills, category, experience, DEFAULT_PROFILE)


def test_scoring_is_explainable_bounded_and_java_is_ranked_highest():
    now = datetime.now(timezone.utc)
    java = _score_job(
        {
            "title": "Java Developer",
            "company": "Acme",
            "location": "Bengaluru, India",
            "work_mode": "remote",
            "description": "Fresher role building Spring Boot APIs",
            "posted_at": now.isoformat(),
        },
        JobCategory.JAVA_BACKEND,
        ["Java", "Spring Boot"],
    )
    mern = _score_job(
        {
            "title": "MERN Stack Developer",
            "company": "Acme",
            "location": "India",
            "description": "Fresher role",
            "posted_at": now.isoformat(),
        },
        JobCategory.MERN_FULL_STACK,
        ["MongoDB", "Express.js", "React", "Node.js"],
    )
    assert java.total == 100
    assert sum(java.breakdown.values()) == java.total
    assert 0 <= mern.total < java.total <= 100
    assert java.breakdown["technology"] == 30
    assert java.reasons


def test_scoring_unknown_location_and_posting_date_are_transparent():
    job = NormalizedJobData(
        title="Software Engineer",
        company="Acme",
        location="",
        description="Build software",
    )
    result = score_job(
        job,
        [],
        JobCategory.SOFTWARE_ENGINEERING,
        classify_experience(job.title, job.description),
        DEFAULT_PROFILE,
    )
    assert result.total < 100
    assert any("Location is missing" in reason for reason in result.reasons)
    assert any("Posting date is unknown" in reason for reason in result.reasons)


def test_scoring_normalizes_configured_weights_and_uses_posted_at_only():
    job = normalize_job_payload(
        {
            "title": "Java Developer",
            "company": "Acme",
            "location": "Remote",
            "description": "Fresher role",
            "posted_at": (datetime.now(timezone.utc) - timedelta(days=60)).isoformat(),
        }
    )
    result = score_job(
        job,
        ["Java"],
        JobCategory.JAVA_BACKEND,
        classify_experience(job.title, job.description),
        DEFAULT_PROFILE,
        ScoreWeights(technology=50, experience=10, role=20, location=10, freshness=10),
    )
    assert sum(result.breakdown.values()) == result.total
    assert result.total <= 100
    assert result.breakdown["freshness"] < 10