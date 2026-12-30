from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ProcessingRun(Base):
    __tablename__ = "processing_runs"
    __table_args__ = (
        CheckConstraint(
            "batch_size >= 1 AND batch_size <= 500",
            name="ck_processing_runs_batch_size",
        ),
        CheckConstraint("fetched_count >= 0", name="ck_processing_runs_fetched_count"),
        CheckConstraint("processed_count >= 0", name="ck_processing_runs_processed_count"),
        CheckConstraint("duplicate_count >= 0", name="ck_processing_runs_duplicate_count"),
        CheckConstraint("failed_count >= 0", name="ck_processing_runs_failed_count"),
        CheckConstraint("skipped_count >= 0", name="ck_processing_runs_skipped_count"),
        CheckConstraint("retry_count >= 0", name="ck_processing_runs_retry_count"),
        CheckConstraint(
            "processed_count + duplicate_count <= fetched_count",
            name="ck_processing_runs_handled_le_fetched",
        ),
        Index("ix_processing_runs_started_at", "started_at"),
        Index("ix_processing_runs_status_started", "status", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="RUNNING", server_default=text("'RUNNING'")
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    batch_size: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default=text("100")
    )
    fetched_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    processed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    duplicate_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    failed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    skipped_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    error_message: Mapped[str | None] = mapped_column(Text)


class JobDuplicateCandidate(Base):
    __tablename__ = "job_duplicate_candidates"
    __table_args__ = (
        UniqueConstraint("job_id", "candidate_job_id", name="uq_job_duplicate_candidate_pair"),
        CheckConstraint("job_id <> candidate_job_id", name="ck_job_duplicate_candidate_distinct"),
        CheckConstraint(
            "similarity_score >= 0 AND similarity_score <= 1",
            name="ck_job_duplicate_candidate_similarity",
        ),
        Index("ix_job_duplicate_candidates_candidate_job_id", "candidate_job_id"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    candidate_job_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    similarity_score: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )