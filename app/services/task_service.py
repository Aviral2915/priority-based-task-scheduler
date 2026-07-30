"""
TaskService — business logic layer.

Orchestrates the repository (persistence), scheduler engine (heap), and
worker pool (execution). The API layer calls this service; it never
touches the DB or engine directly.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.models.db import TaskRecord
from app.models.domain import PRIORITY_WEIGHT, HeapItem, Priority, TaskStatus
from app.models.schemas import TaskCreate, TaskUpdate
from app.repository.sqlite_repo import SQLiteTaskRepository
from app.scheduler.engine import HeapSchedulerEngine
from app.scheduler.worker import WorkerPool, calculate_backoff_delay

logger = logging.getLogger("scheduler.service")


class TaskService:
    """Business logic for task lifecycle management.

    Coordinates between:
    - Repository: persistent storage (DB)
    - Engine: in-memory priority queue (heap)
    - Worker: task execution (thread pool)
    """

    def __init__(
        self,
        engine: HeapSchedulerEngine,
        worker: WorkerPool,
        session_factory: callable,
    ):
        self._engine = engine
        self._worker = worker
        self._session_factory = session_factory

    @staticmethod
    def _ensure_utc(dt: datetime) -> datetime:
        """Ensure a datetime is timezone-aware (UTC).

        Pydantic may parse datetime strings without timezone info as naive.
        The heap engine compares with datetime.now(timezone.utc), so all
        stored datetimes must be timezone-aware to avoid TypeError.
        """
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt

    def _get_repo(self, session: Session) -> SQLiteTaskRepository:
        """Create a repository instance for a given session."""
        return SQLiteTaskRepository(session)

    # ------------------------------------------------------------------
    # CRUD Operations
    # ------------------------------------------------------------------

    def create_task(self, data: TaskCreate) -> TaskRecord:
        """Create a new task, persist to DB, and push onto the heap.

        Returns the created TaskRecord.
        """
        session = self._session_factory()
        try:
            repo = self._get_repo(session)
            scheduled_time = self._ensure_utc(data.scheduled_time)
            task = TaskRecord(
                title=data.title,
                priority=data.priority.value,
                scheduled_time=scheduled_time,
                max_retry=data.max_retry,
                status=TaskStatus.PENDING.value,
            )
            task = repo.create(task)

            # Push to in-memory heap
            self._engine.push(
                task_id=task.task_id,
                scheduled_time=task.scheduled_time,
                priority=PRIORITY_WEIGHT[Priority(task.priority)],
            )
            logger.info("Created task %s: '%s' [%s]", task.task_id, task.title, task.priority)
            return task
        finally:
            session.close()

    def get_task(self, task_id: str) -> Optional[TaskRecord]:
        """Get a task by ID."""
        session = self._session_factory()
        try:
            repo = self._get_repo(session)
            return repo.get_by_id(task_id)
        finally:
            session.close()

    def update_task(self, task_id: str, data: TaskUpdate) -> Optional[TaskRecord]:
        """Update a task's mutable fields.

        If priority or scheduled_time changes, re-push to the heap
        (old entry is lazily cancelled).
        """
        session = self._session_factory()
        try:
            repo = self._get_repo(session)
            task = repo.get_by_id(task_id)
            if task is None:
                return None

            if task.status != TaskStatus.PENDING.value:
                logger.warning("Cannot update task %s in status %s", task_id, task.status)
                return None

            update_fields = data.model_dump(exclude_unset=True)
            if not update_fields:
                return task

            # Convert priority enum to string value if present
            if "priority" in update_fields and update_fields["priority"] is not None:
                update_fields["priority"] = update_fields["priority"].value

            if "scheduled_time" in update_fields and update_fields["scheduled_time"] is not None:
                update_fields["scheduled_time"] = self._ensure_utc(update_fields["scheduled_time"])

            task = repo.update(task_id, **update_fields)

            # Re-push to heap if scheduling-relevant fields changed
            if "priority" in update_fields or "scheduled_time" in update_fields:
                self._engine.push(
                    task_id=task.task_id,
                    scheduled_time=task.scheduled_time,
                    priority=PRIORITY_WEIGHT[Priority(task.priority)],
                )
                logger.info("Re-pushed task %s to heap after update", task_id)

            return task
        finally:
            session.close()

    def cancel_task(self, task_id: str) -> Optional[TaskRecord]:
        """Cancel a pending task. Marks DB as CANCELLED and removes from heap."""
        session = self._session_factory()
        try:
            repo = self._get_repo(session)
            task = repo.get_by_id(task_id)
            if task is None:
                return None

            if task.status not in (TaskStatus.PENDING.value, TaskStatus.FAILED.value):
                logger.warning("Cannot cancel task %s in status %s", task_id, task.status)
                return None

            task = repo.update(task_id, status=TaskStatus.CANCELLED.value)
            self._engine.cancel(task_id)
            logger.info("Cancelled task %s", task_id)
            return task
        finally:
            session.close()

    # ------------------------------------------------------------------
    # Query Operations
    # ------------------------------------------------------------------

    def list_tasks_by_status(
        self, status: str, limit: int = 50, offset: int = 0
    ) -> tuple[list[TaskRecord], int]:
        """List tasks filtered by status with pagination."""
        session = self._session_factory()
        try:
            repo = self._get_repo(session)
            return repo.list_by_status(status, limit, offset)
        finally:
            session.close()

    def get_metrics(self) -> dict:
        """Gather scheduler metrics for the /metrics endpoint."""
        session = self._session_factory()
        try:
            repo = self._get_repo(session)
            counts = repo.count_by_status()
            completed = counts.get("COMPLETED", 0)
            failed = counts.get("FAILED", 0)
            total_finished = completed + failed
            success_rate = (completed / total_finished) if total_finished > 0 else 0.0

            return {
                "queue_size": self._engine.size,
                "tasks_pending": counts.get("PENDING", 0),
                "tasks_running": counts.get("RUNNING", 0),
                "tasks_completed": completed,
                "tasks_failed": failed,
                "tasks_cancelled": counts.get("CANCELLED", 0),
                "success_rate": round(success_rate, 4),
            }
        finally:
            session.close()

    # ------------------------------------------------------------------
    # Execution (called by the poller)
    # ------------------------------------------------------------------

    def dispatch_due_tasks(self, due_items: list[HeapItem]) -> None:
        """Dispatch due tasks to the worker pool for execution.

        Called by the SchedulerPoller when it finds due tasks.
        """
        for item in due_items:
            # Mark task as RUNNING in DB
            session = self._session_factory()
            try:
                repo = self._get_repo(session)
                task = repo.get_by_id(item.task_id)
                if task is None or task.status != TaskStatus.PENDING.value:
                    logger.debug("Skipping task %s (not PENDING)", item.task_id)
                    continue
                repo.update(item.task_id, status=TaskStatus.RUNNING.value)
            finally:
                session.close()

            # Submit to worker pool with success/failure callbacks
            self._worker.submit(
                task_id=item.task_id,
                on_success=self._on_task_success,
                on_failure=self._on_task_failure,
            )

    def _on_task_success(self, task_id: str) -> None:
        """Callback when a task completes successfully."""
        session = self._session_factory()
        try:
            repo = self._get_repo(session)
            repo.update(task_id, status=TaskStatus.COMPLETED.value, result="OK")
            logger.info("Task %s completed", task_id)
        finally:
            session.close()

    def _on_task_failure(self, task_id: str, error_message: str) -> None:
        """Callback when a task fails. Implements retry with exponential backoff.

        If retry_count < max_retry: schedule a retry with backoff delay.
        If retry_count >= max_retry: mark as permanently FAILED.
        """
        session = self._session_factory()
        try:
            repo = self._get_repo(session)
            task = repo.get_by_id(task_id)
            if task is None:
                return

            new_retry_count = task.retry_count + 1

            if new_retry_count < task.max_retry:
                # Schedule retry with exponential backoff
                backoff = calculate_backoff_delay(new_retry_count)
                retry_time = datetime.now(timezone.utc) + backoff
                repo.update(
                    task_id,
                    status=TaskStatus.PENDING.value,
                    retry_count=new_retry_count,
                    scheduled_time=retry_time,
                    error_message=error_message,
                )
                # Re-push to heap with new scheduled time
                self._engine.push(
                    task_id=task_id,
                    scheduled_time=retry_time,
                    priority=PRIORITY_WEIGHT[Priority(task.priority)],
                )
                logger.info(
                    "Task %s failed, retry %d/%d scheduled at %s (backoff=%.1fs)",
                    task_id, new_retry_count, task.max_retry, retry_time, backoff.total_seconds(),
                )
            else:
                # Exhausted all retries — mark as permanently FAILED
                repo.update(
                    task_id,
                    status=TaskStatus.FAILED.value,
                    retry_count=new_retry_count,
                    error_message=error_message,
                )
                logger.warning(
                    "Task %s permanently FAILED after %d retries", task_id, new_retry_count
                )
        finally:
            session.close()

    # ------------------------------------------------------------------
    # Recovery (called on startup)
    # ------------------------------------------------------------------

    def recover_tasks(self) -> int:
        """Recover pending and stale running tasks from DB into the heap.

        Called during application startup to rebuild in-memory state.
        - PENDING tasks are re-queued.
        - RUNNING tasks (crashed mid-execution) are reset to PENDING.

        Returns the number of recovered tasks.
        """
        session = self._session_factory()
        try:
            repo = self._get_repo(session)

            # Reset stale RUNNING tasks to PENDING (crash recovery)
            stale = repo.get_stale_running(datetime.now(timezone.utc))
            for task in stale:
                repo.update(task.task_id, status=TaskStatus.PENDING.value)
                logger.info("Reset stale RUNNING task %s to PENDING", task.task_id)

            # Load all PENDING tasks into the heap
            pending_tasks, _ = repo.list_by_status(TaskStatus.PENDING.value, limit=10000)
            items = [
                (t.task_id, t.scheduled_time, PRIORITY_WEIGHT[Priority(t.priority)])
                for t in pending_tasks
            ]
            self._engine.reload(items)
            logger.info("Recovered %d tasks from database", len(items))
            return len(items)
        finally:
            session.close()
