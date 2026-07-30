"""
Concrete SQLite repository implementation using SQLAlchemy.

All database queries are parameterized via the ORM — no raw SQL injection risk.
Each method operates within its own session scope.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.db import TaskRecord
from app.repository.base import AbstractTaskRepository


class SQLiteTaskRepository(AbstractTaskRepository):
    """SQLAlchemy-backed repository for task persistence."""

    def __init__(self, session: Session):
        self._session = session

    def create(self, task: TaskRecord) -> TaskRecord:
        """Persist a new task. Returns the created record."""
        self._session.add(task)
        self._session.commit()
        self._session.refresh(task)
        return task

    def get_by_id(self, task_id: str) -> Optional[TaskRecord]:
        """Retrieve a task by UUID. Returns None if not found."""
        return self._session.query(TaskRecord).filter(
            TaskRecord.task_id == task_id
        ).first()

    def update(self, task_id: str, **fields) -> Optional[TaskRecord]:
        """Update specific fields on a task. Returns updated record or None."""
        task = self.get_by_id(task_id)
        if task is None:
            return None
        for key, value in fields.items():
            if hasattr(task, key):
                setattr(task, key, value)
        self._session.commit()
        self._session.refresh(task)
        return task

    def list_by_status(
        self, status: str, limit: int = 50, offset: int = 0
    ) -> tuple[list[TaskRecord], int]:
        """List tasks by status with simple limit/offset pagination."""
        query = self._session.query(TaskRecord).filter(TaskRecord.status == status)
        total = query.count()
        tasks = (
            query
            .order_by(TaskRecord.scheduled_time.asc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return tasks, total

    def get_due_tasks(self, before: datetime, limit: int = 100) -> list[TaskRecord]:
        """Get PENDING tasks due before the given time.

        Uses the composite index ix_status_scheduled_time for efficient lookup.
        """
        return (
            self._session.query(TaskRecord)
            .filter(
                TaskRecord.status == "PENDING",
                TaskRecord.scheduled_time <= before,
            )
            .order_by(TaskRecord.scheduled_time.asc())
            .limit(limit)
            .all()
        )

    def get_failed_retryable(self, limit: int = 50) -> list[TaskRecord]:
        """Get FAILED tasks eligible for retry (retry_count < max_retry)."""
        return (
            self._session.query(TaskRecord)
            .filter(
                TaskRecord.status == "FAILED",
                TaskRecord.retry_count < TaskRecord.max_retry,
            )
            .order_by(TaskRecord.scheduled_time.asc())
            .limit(limit)
            .all()
        )

    def count_by_status(self) -> dict[str, int]:
        """Count tasks grouped by status for metrics."""
        rows = (
            self._session.query(TaskRecord.status, func.count(TaskRecord.task_id))
            .group_by(TaskRecord.status)
            .all()
        )
        return {status: count for status, count in rows}

    def get_stale_running(self, before: datetime) -> list[TaskRecord]:
        """Get tasks stuck in RUNNING state (for crash recovery).

        Tasks that have been RUNNING since before the given timestamp
        are likely orphaned from a previous crash.
        """
        return (
            self._session.query(TaskRecord)
            .filter(
                TaskRecord.status == "RUNNING",
                TaskRecord.updated_at <= before,
            )
            .all()
        )
