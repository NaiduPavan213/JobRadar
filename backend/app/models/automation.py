from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AutomationExecution(Base):
    __tablename__ = "automation_executions"
    __table_args__ = (
        CheckConstraint(
            "execution_type IN ('COLLECTION', 'PROCESSING', 'SOURCE_HEALTH', 'CLEANUP')",
            name="ck_automation_executions_type",
        ),
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', "
            "'PARTIALLY_COMPLETED', 'FAILED')",
            name="ck_automation_executions_status",
        ),
        CheckConstraint("fetched_count >= 0", name="ck_automation_executions_fetched_count"),
        CheckConstraint("accepted_count >= 0", name="ck_automation_executions_accepted_count"),
        CheckConstraint("duplicate_count >= 0", name="ck_automation_executions_duplicate_count"),
        CheckConstraint("processed_count >= 0", name="ck_automation_executions_processed_count"),
        CheckConstraint("failed_count >= 0", name="ck_automation_executions_failed_count"),
        CheckConstraint("retry_count >= 0", name="ck_automation_executions_retry_count"),
        Index("ix_automation_executions_type_started", "execution_type", "started_at"),
        Index("ix_automation_executions_status_started", "status", "started_at"),
        Index("ix_automation_executions_source_id", "source_id"),
        Index(
            "uq_automation_executions_active_type",
            "execution_type",
            unique=True,
            postgresql_where=text("status = 'RUNNING'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    execution_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("job_sources.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="RUNNING", server_default=text("'RUNNING'")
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
    processed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    failed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    error_details: Mapped[str | None] = mapped_column(Text)


class AutomationState(Base):
    __tablename__ = "automation_state"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_automation_state_singleton"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    paused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
