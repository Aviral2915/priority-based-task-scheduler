"""
SQLAlchemy ORM model for the tasks table.

Uses UUID primary key and includes audit fields (created_at, updated_at).
Indexed on (status, scheduled_time) for efficient due-task queries.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, String, Integer, DateTime, Index, Text
from sqlalchemy.sql import func

from app.database import Base


def _utcnow() -> datetime:
    """Return current UTC time."""
    return datetime.now(timezone.utc)


class TaskRecord(Base):
    """Persistent task record stored in the database."""

    __tablename__ = "tasks"

    task_id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String(255), nullable=False)
    priority = Column(String(10), nullable=False, index=True)  # HIGH, MEDIUM, LOW
    scheduled_time = Column(DateTime, nullable=False)
    status = Column(String(20), nullable=False, default="PENDING", index=True)
    retry_count = Column(Integer, nullable=False, default=0)
    max_retry = Column(Integer, nullable=False, default=3)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_at = Column(DateTime, nullable=False, default=_utcnow, onupdate=_utcnow)
    result = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)

    # Composite index for the most common query: "find PENDING tasks due before now"
    __table_args__ = (
        Index("ix_status_scheduled_time", "status", "scheduled_time"),
    )

    def __repr__(self) -> str:
        return (
            f"<TaskRecord(task_id={self.task_id!r}, title={self.title!r}, "
            f"status={self.status!r}, priority={self.priority!r})>"
        )
