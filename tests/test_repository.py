"""Integration tests for SQLiteTaskRepository.

Tests run against a real in-memory SQLite database to verify
query correctness, pagination, and index usage.
"""

import uuid
from datetime import datetime, timedelta, timezone

from app.models.db import TaskRecord
from app.models.domain import Priority, TaskStatus


def test_create_and_get_by_id(repo):
    """Create a task and retrieve it by ID."""
    task_id = str(uuid.uuid4())
    record = TaskRecord(
        task_id=task_id,
        title="Test Task",
        priority=Priority.HIGH.value,
        scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    created = repo.create(record)
    assert created.task_id == task_id

    fetched = repo.get_by_id(task_id)
    assert fetched is not None
    assert fetched.title == "Test Task"
    assert fetched.priority == Priority.HIGH.value


def test_update_fields(repo):
    """Update specific fields on an existing task."""
    task_id = str(uuid.uuid4())
    record = TaskRecord(
        task_id=task_id,
        title="Original",
        priority=Priority.HIGH.value,
        scheduled_time=datetime.now(timezone.utc),
    )
    repo.create(record)

    updated = repo.update(task_id, priority=Priority.LOW.value, title="Updated")
    assert updated is not None
    assert updated.priority == Priority.LOW.value
    assert updated.title == "Updated"

    fetched = repo.get_by_id(task_id)
    assert fetched.priority == Priority.LOW.value


def test_list_by_status_with_pagination(repo):
    """List tasks by status with limit/offset pagination."""
    for i in range(5):
        repo.create(TaskRecord(
            task_id=str(uuid.uuid4()),
            title=f"Task {i}",
            priority=Priority.HIGH.value,
            status=TaskStatus.PENDING.value,
            scheduled_time=datetime.now(timezone.utc) + timedelta(minutes=i),
        ))

    tasks, total = repo.list_by_status(TaskStatus.PENDING.value, limit=2, offset=0)
    assert len(tasks) == 2
    assert total == 5

    tasks, total = repo.list_by_status(TaskStatus.PENDING.value, limit=2, offset=4)
    assert len(tasks) == 1
    assert total == 5


def test_get_due_tasks(repo):
    """Get only PENDING tasks with scheduled_time in the past."""
    now = datetime.now(timezone.utc)
    due_id = str(uuid.uuid4())
    future_id = str(uuid.uuid4())

    repo.create(TaskRecord(
        task_id=due_id,
        title="Due",
        priority=Priority.HIGH.value,
        scheduled_time=now - timedelta(minutes=5),
    ))
    repo.create(TaskRecord(
        task_id=future_id,
        title="Not Due",
        priority=Priority.HIGH.value,
        scheduled_time=now + timedelta(minutes=5),
    ))

    due_tasks = repo.get_due_tasks(now)
    assert len(due_tasks) == 1
    assert due_tasks[0].task_id == due_id


def test_get_failed_retryable(repo):
    """Only FAILED tasks with retry_count < max_retry are returned."""
    repo.create(TaskRecord(
        task_id=str(uuid.uuid4()),
        title="Retryable",
        priority=Priority.HIGH.value,
        status=TaskStatus.FAILED.value,
        retry_count=1,
        max_retry=3,
        scheduled_time=datetime.now(timezone.utc),
    ))
    repo.create(TaskRecord(
        task_id=str(uuid.uuid4()),
        title="Exhausted",
        priority=Priority.HIGH.value,
        status=TaskStatus.FAILED.value,
        retry_count=3,
        max_retry=3,
        scheduled_time=datetime.now(timezone.utc),
    ))

    tasks = repo.get_failed_retryable()
    assert len(tasks) == 1
    assert tasks[0].title == "Retryable"


def test_count_by_status(repo):
    """Count tasks grouped by status."""
    repo.create(TaskRecord(
        task_id=str(uuid.uuid4()), title="P1",
        priority=Priority.HIGH.value,
        status=TaskStatus.PENDING.value,
        scheduled_time=datetime.now(timezone.utc),
    ))
    repo.create(TaskRecord(
        task_id=str(uuid.uuid4()), title="P2",
        priority=Priority.HIGH.value,
        status=TaskStatus.PENDING.value,
        scheduled_time=datetime.now(timezone.utc),
    ))
    repo.create(TaskRecord(
        task_id=str(uuid.uuid4()), title="C1",
        priority=Priority.HIGH.value,
        status=TaskStatus.COMPLETED.value,
        scheduled_time=datetime.now(timezone.utc),
    ))

    counts = repo.count_by_status()
    assert counts.get("PENDING") == 2
    assert counts.get("COMPLETED") == 1


def test_get_stale_running(repo):
    """Get tasks stuck in RUNNING state (crash recovery)."""
    now = datetime.now(timezone.utc)
    stale_id = str(uuid.uuid4())

    repo.create(TaskRecord(
        task_id=stale_id,
        title="Stale",
        priority=Priority.HIGH.value,
        status=TaskStatus.RUNNING.value,
        scheduled_time=now,
    ))
    repo.create(TaskRecord(
        task_id=str(uuid.uuid4()),
        title="Fresh",
        priority=Priority.HIGH.value,
        status=TaskStatus.RUNNING.value,
        scheduled_time=now,
    ))

    # Query for tasks running since before "now + 1 minute" — should get both
    stale_tasks = repo.get_stale_running(now + timedelta(minutes=1))
    assert len(stale_tasks) == 2

    # Query for tasks running since before a time far in the past — should get none
    stale_tasks = repo.get_stale_running(now - timedelta(hours=1))
    assert len(stale_tasks) == 0
