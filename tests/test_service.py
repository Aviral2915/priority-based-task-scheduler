"""Unit tests for TaskService — business logic layer.

Tests use a real in-memory SQLite database to verify the service
correctly coordinates between repository, engine, and worker.
"""

import uuid
from datetime import datetime, timedelta, timezone

from app.models.domain import PRIORITY_WEIGHT, Priority, TaskStatus
from app.models.schemas import TaskCreate, TaskUpdate


def test_create_task(service, sample_task_data, engine):
    """Creating a task persists to DB and pushes to heap."""
    task_create = TaskCreate(**sample_task_data)
    task = service.create_task(task_create)

    assert task.title == sample_task_data["title"]
    assert task.priority == Priority.HIGH.value
    assert task.status == TaskStatus.PENDING.value
    assert task.task_id is not None
    assert engine.size == 1


def test_get_task_found(service, sample_task_data):
    """Retrieving an existing task returns it."""
    created = service.create_task(TaskCreate(**sample_task_data))
    found = service.get_task(created.task_id)
    assert found is not None
    assert found.task_id == created.task_id


def test_get_task_not_found(service):
    """Retrieving a non-existent task returns None."""
    assert service.get_task(str(uuid.uuid4())) is None


def test_update_task_changes_priority(service, sample_task_data, engine):
    """Updating priority re-pushes to heap with new priority weight."""
    created = service.create_task(TaskCreate(**sample_task_data))
    update_data = TaskUpdate(priority=Priority.LOW)
    updated = service.update_task(created.task_id, update_data)

    assert updated is not None
    assert updated.priority == Priority.LOW.value
    # Engine should still have 1 active item (old entry lazily cancelled)
    assert engine.size == 1


def test_cancel_task(service, sample_task_data, engine):
    """Cancelling sets status to CANCELLED and removes from heap."""
    created = service.create_task(TaskCreate(**sample_task_data))
    result = service.cancel_task(created.task_id)

    assert result is not None
    assert result.status == TaskStatus.CANCELLED.value
    assert engine.size == 0


def test_cancel_non_pending_task(service, sample_task_data, session_factory):
    """Cannot cancel a task that's already RUNNING."""
    created = service.create_task(TaskCreate(**sample_task_data))

    # Manually change status to RUNNING in DB
    session = session_factory()
    try:
        from app.repository.sqlite_repo import SQLiteTaskRepository
        repo = SQLiteTaskRepository(session)
        repo.update(created.task_id, status=TaskStatus.RUNNING.value)
    finally:
        session.close()

    result = service.cancel_task(created.task_id)
    assert result is None


def test_list_tasks_by_status(service, sample_task_data):
    """List returns tasks filtered by status with count."""
    service.create_task(TaskCreate(**sample_task_data))

    tasks, total = service.list_tasks_by_status(TaskStatus.PENDING.value)
    assert total == 1
    assert len(tasks) == 1

    tasks, total = service.list_tasks_by_status(TaskStatus.COMPLETED.value)
    assert total == 0


def test_get_metrics(service, sample_task_data, session_factory):
    """Metrics return correct counts and success_rate."""
    created = service.create_task(TaskCreate(**sample_task_data))

    metrics = service.get_metrics()
    assert metrics["tasks_pending"] == 1
    assert metrics["tasks_completed"] == 0
    assert metrics["success_rate"] == 0.0

    # Mark as completed in DB
    session = session_factory()
    try:
        from app.repository.sqlite_repo import SQLiteTaskRepository
        repo = SQLiteTaskRepository(session)
        repo.update(created.task_id, status=TaskStatus.COMPLETED.value)
    finally:
        session.close()

    metrics = service.get_metrics()
    assert metrics["tasks_completed"] == 1
    assert metrics["success_rate"] == 1.0


def test_recover_tasks(service, sample_task_data, engine):
    """Recovery reloads PENDING tasks from DB into the heap."""
    service.create_task(TaskCreate(**sample_task_data))
    service.create_task(TaskCreate(**sample_task_data))

    # Simulate crash: clear the heap
    while engine.pop():
        pass
    assert engine.size == 0

    recovered = service.recover_tasks()
    assert recovered == 2
    assert engine.size == 2
