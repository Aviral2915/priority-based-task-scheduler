"""
Abstract repository interface.

Defines the contract that any concrete repository must implement.
This enables swapping SQLite for PostgreSQL (or an in-memory mock)
without touching service or scheduler code — Dependency Inversion Principle.
"""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Optional

from app.models.db import TaskRecord


class AbstractTaskRepository(ABC):
    """Abstract base class for task persistence operations."""

    @abstractmethod
    def create(self, task: TaskRecord) -> TaskRecord:
        """Persist a new task. Returns the created record."""
        ...

    @abstractmethod
    def get_by_id(self, task_id: str) -> Optional[TaskRecord]:
        """Retrieve a task by its UUID. Returns None if not found."""
        ...

    @abstractmethod
    def update(self, task_id: str, **fields) -> Optional[TaskRecord]:
        """Update specific fields on a task. Returns updated record or None."""
        ...

    @abstractmethod
    def list_by_status(
        self, status: str, limit: int = 50, offset: int = 0
    ) -> tuple[list[TaskRecord], int]:
        """List tasks filtered by status with pagination. Returns (tasks, total_count)."""
        ...

    @abstractmethod
    def get_due_tasks(self, before: datetime, limit: int = 100) -> list[TaskRecord]:
        """Get PENDING tasks with scheduled_time <= before, ordered by scheduled_time."""
        ...

    @abstractmethod
    def get_failed_retryable(self, limit: int = 50) -> list[TaskRecord]:
        """Get FAILED tasks where retry_count < max_retry."""
        ...

    @abstractmethod
    def count_by_status(self) -> dict[str, int]:
        """Count tasks grouped by status. Returns {status_name: count}."""
        ...

    @abstractmethod
    def get_stale_running(self, before: datetime) -> list[TaskRecord]:
        """Get tasks stuck in RUNNING status since before given time (crash recovery)."""
        ...
