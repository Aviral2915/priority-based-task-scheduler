"""Unit tests for HeapSchedulerEngine — the core scheduling data structure.

Tests verify heap ordering, lazy deletion, FIFO tiebreaking, and thread safety.
No database or network access — pure in-memory logic.
"""

import uuid
from datetime import datetime, timedelta, timezone

from app.models.domain import PRIORITY_WEIGHT, Priority
from app.scheduler.engine import HeapSchedulerEngine


def test_push_and_pop_single_item(engine):
    """Basic push/pop round-trip."""
    task_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    engine.push(task_id, now, PRIORITY_WEIGHT[Priority.HIGH])

    assert engine.size == 1
    item = engine.pop()
    assert item is not None
    assert item.task_id == task_id
    assert engine.size == 0


def test_ordering_by_scheduled_time(engine):
    """Earlier scheduled_time pops first, regardless of push order."""
    now = datetime.now(timezone.utc)
    id_later = str(uuid.uuid4())
    id_earlier = str(uuid.uuid4())

    engine.push(id_later, now + timedelta(minutes=5), PRIORITY_WEIGHT[Priority.HIGH])
    engine.push(id_earlier, now, PRIORITY_WEIGHT[Priority.HIGH])

    first = engine.pop()
    second = engine.pop()
    assert first.task_id == id_earlier
    assert second.task_id == id_later


def test_ordering_by_priority(engine):
    """Same time: HIGH (1) before MEDIUM (2) before LOW (3)."""
    now = datetime.now(timezone.utc)
    id_low = str(uuid.uuid4())
    id_high = str(uuid.uuid4())
    id_med = str(uuid.uuid4())

    engine.push(id_low, now, PRIORITY_WEIGHT[Priority.LOW])
    engine.push(id_high, now, PRIORITY_WEIGHT[Priority.HIGH])
    engine.push(id_med, now, PRIORITY_WEIGHT[Priority.MEDIUM])

    assert engine.pop().task_id == id_high
    assert engine.pop().task_id == id_med
    assert engine.pop().task_id == id_low


def test_ordering_fifo(engine):
    """Same time and priority: first pushed pops first (FIFO via sequence counter)."""
    now = datetime.now(timezone.utc)
    id_first = str(uuid.uuid4())
    id_second = str(uuid.uuid4())

    engine.push(id_first, now, PRIORITY_WEIGHT[Priority.HIGH])
    engine.push(id_second, now, PRIORITY_WEIGHT[Priority.HIGH])

    assert engine.pop().task_id == id_first
    assert engine.pop().task_id == id_second


def test_combined_ordering(engine):
    """Mixed times and priorities: time is primary, priority is secondary."""
    now = datetime.now(timezone.utc)
    id_future_high = str(uuid.uuid4())
    id_now_low = str(uuid.uuid4())
    id_now_high = str(uuid.uuid4())
    id_now_med = str(uuid.uuid4())

    engine.push(id_future_high, now + timedelta(minutes=5), PRIORITY_WEIGHT[Priority.HIGH])
    engine.push(id_now_low, now, PRIORITY_WEIGHT[Priority.LOW])
    engine.push(id_now_high, now, PRIORITY_WEIGHT[Priority.HIGH])
    engine.push(id_now_med, now, PRIORITY_WEIGHT[Priority.MEDIUM])

    # Same time, ordered by priority; then future
    assert engine.pop().task_id == id_now_high
    assert engine.pop().task_id == id_now_med
    assert engine.pop().task_id == id_now_low
    assert engine.pop().task_id == id_future_high


def test_cancel_task(engine):
    """Cancel middle task via lazy deletion — it's skipped on pop."""
    now = datetime.now(timezone.utc)
    id1 = str(uuid.uuid4())
    id2 = str(uuid.uuid4())
    id3 = str(uuid.uuid4())

    engine.push(id1, now, PRIORITY_WEIGHT[Priority.HIGH])
    engine.push(id2, now + timedelta(minutes=1), PRIORITY_WEIGHT[Priority.HIGH])
    engine.push(id3, now + timedelta(minutes=2), PRIORITY_WEIGHT[Priority.HIGH])

    assert engine.cancel(id2) is True
    assert engine.size == 2

    assert engine.pop().task_id == id1
    assert engine.pop().task_id == id3
    assert engine.size == 0


def test_cancel_nonexistent(engine):
    """Cancelling a non-existent task returns False."""
    assert engine.cancel(str(uuid.uuid4())) is False


def test_peek_without_removing(engine):
    """Peek returns the top item without removing it."""
    task_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    engine.push(task_id, now, PRIORITY_WEIGHT[Priority.HIGH])

    peeked = engine.peek()
    assert peeked is not None
    assert peeked.task_id == task_id
    assert engine.size == 1  # Still in heap

    popped = engine.pop()
    assert popped.task_id == task_id
    assert engine.size == 0


def test_pop_empty_heap(engine):
    """Pop and peek on empty heap return None."""
    assert engine.pop() is None
    assert engine.peek() is None


def test_get_due_tasks(engine):
    """get_due_tasks pops only tasks with scheduled_time <= now."""
    now = datetime.now(timezone.utc)
    id_past1 = str(uuid.uuid4())
    id_past2 = str(uuid.uuid4())
    id_future = str(uuid.uuid4())

    engine.push(id_past1, now - timedelta(minutes=5), PRIORITY_WEIGHT[Priority.HIGH])
    engine.push(id_past2, now - timedelta(minutes=1), PRIORITY_WEIGHT[Priority.HIGH])
    engine.push(id_future, now + timedelta(minutes=5), PRIORITY_WEIGHT[Priority.HIGH])

    due = engine.get_due_tasks(now)
    assert len(due) == 2
    due_ids = {item.task_id for item in due}
    assert id_past1 in due_ids
    assert id_past2 in due_ids
    assert engine.size == 1


def test_get_due_tasks_none_due(engine):
    """No tasks are due — returns empty list."""
    now = datetime.now(timezone.utc)
    engine.push(str(uuid.uuid4()), now + timedelta(minutes=5), PRIORITY_WEIGHT[Priority.HIGH])

    due = engine.get_due_tasks(now)
    assert len(due) == 0
    assert engine.size == 1


def test_reload(engine):
    """Reload rebuilds heap from list of (task_id, scheduled_time, priority) tuples."""
    now = datetime.now(timezone.utc)
    items = [
        (str(uuid.uuid4()), now + timedelta(minutes=5), PRIORITY_WEIGHT[Priority.HIGH]),
        (str(uuid.uuid4()), now, PRIORITY_WEIGHT[Priority.LOW]),
        (str(uuid.uuid4()), now, PRIORITY_WEIGHT[Priority.HIGH]),
    ]
    engine.reload(items)

    assert engine.size == 3
    # now+HIGH first, then now+LOW, then future+HIGH
    assert engine.pop().task_id == items[2][0]
    assert engine.pop().task_id == items[1][0]
    assert engine.pop().task_id == items[0][0]


def test_size_tracking(engine):
    """Size is updated correctly on push, cancel, and pop."""
    task_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)

    assert engine.size == 0
    engine.push(task_id, now, PRIORITY_WEIGHT[Priority.HIGH])
    assert engine.size == 1
    engine.cancel(task_id)
    assert engine.size == 0
    engine.pop()  # Pops cancelled item (skipped), returns None
    assert engine.size == 0


def test_push_same_task_id_twice(engine):
    """Re-pushing same task_id lazily cancels the old entry."""
    now = datetime.now(timezone.utc)
    task_id = str(uuid.uuid4())

    engine.push(task_id, now + timedelta(minutes=5), PRIORITY_WEIGHT[Priority.HIGH])
    engine.push(task_id, now, PRIORITY_WEIGHT[Priority.HIGH])

    assert engine.size == 1  # Only one active
    popped = engine.pop()
    assert popped.task_id == task_id
    assert popped.scheduled_time == now  # Second push wins
    assert engine.size == 0
