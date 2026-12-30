from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class JobSource(Base):
    __tablename__ = "job_sources"
    __table_args__ = (
        UniqueConstraint("name", name="uq_job_sources_name"),
        CheckConstraint(
            "consecutive_failures >= 0",
            name="ck_job_sources_consecutive_failures",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    base_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    configuration: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    last_successful_collection_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    last_failed_collection_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_error: Mapped[str | None] = mapped_column(Text)
    last_execution_status: Mapped[str | None] = mapped_column(String(30))

    collection_runs: Mapped[list["CollectionRun"]] = relationship(
        back_populates="source", passive_deletes=True
    )
    raw_jobs: Mapped[list["RawJob"]] = relationship(
        back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )
    mappings: Mapped[list["JobSourceMapping"]] = relationship(
        back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )


class CollectionRun(Base):
    __tablename__ = "collection_runs"
    __table_args__ = (
        CheckConstraint("fetched_count >= 0", name="ck_collection_runs_fetched_count"),
        CheckConstraint("accepted_count >= 0", name="ck_collection_runs_accepted_count"),
        CheckConstraint("duplicate_count >= 0", name="ck_collection_runs_duplicate_count"),
        CheckConstraint("failed_count >= 0", name="ck_collection_runs_failed_count"),
        CheckConstraint("retry_count >= 0", name="ck_collection_runs_retry_count"),
        CheckConstraint(
            "accepted_count <= fetched_count", name="ck_collection_runs_accepted_le_fetched"
        ),
        Index(
            "uq_collection_runs_active_source",
            "source_id",
            unique=True,
            postgresql_where=text("status = 'RUNNING'"),
        ),
        Index("ix_collection_runs_status_started", "status", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    source_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("job_sources.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="PENDING", server_default=text("'PENDING'")
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    accepted_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    duplicate_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    failed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    error_message: Mapped[str | None] = mapped_column(Text)

    source: Mapped[JobSource | None] = relationship(back_populates="collection_runs")


class RawJob(Base):
    __tablename__ = "raw_jobs"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_raw_jobs_source_external_id"),
        CheckConstraint(
            "processing_status IN ('PENDING', 'PROCESSING', 'PROCESSED', 'FAILED')",
            name="ck_raw_jobs_processing_status",
        ),
        CheckConstraint("processing_attempts >= 0", name="ck_raw_jobs_processing_attempts"),
        Index(
            "ix_raw_jobs_processing_status_discovered_at",
            "processing_status",
            "discovered_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("job_sources.id", ondelete="CASCADE"), nullable=False
    )
    external_id: Mapped[str | None] = mapped_column(String(255))
    raw_payload: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processing_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="PENDING", server_default=text("'PENDING'")
    )
    processing_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_error: Mapped[str | None] = mapped_column(Text)

    source: Mapped[JobSource] = relationship(back_populates="raw_jobs")
