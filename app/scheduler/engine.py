"""
HeapSchedulerEngine — the core scheduling engine using Python's heapq.

This is the centerpiece of the project. It manages a min-heap of HeapItems
and provides thread-safe operations for pushing, popping, and cancelling tasks.

Time Complexities:
    push:   O(log n)
    pop:    O(log n) amortized — skips cancelled items
    peek:   O(1)
    cancel: O(1) — lazy deletion via task_map
    size:   O(1) — tracked counter
    reload: O(n log n) — heapify after bulk insert

Why heapq instead of sorting?
    Sorting a list on every poll cycle is O(n log n). The heap gives us
    O(log n) per insert and O(log n) per extract-min, making it far more
    efficient for a scheduler that continuously adds and removes tasks.

Thread Safety:
    All heap mutations are protected by a threading.Lock. This prevents
    race conditions when the poller thread pops tasks while the API thread
    pushes new ones concurrently.
"""

import heapq
import logging
import threading
from datetime import datetime, timezone
from typing import Optional

from app.models.domain import HeapItem

logger = logging.getLogger("scheduler.engine")


def _ensure_utc(dt: datetime) -> datetime:
    """Ensure a datetime is timezone-aware (UTC).

    SQLite does not store timezone info, so datetimes read from the DB
    may be naive. This normalizes them to UTC for safe comparison.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class HeapSchedulerEngine:
    """Thread-safe priority queue engine backed by heapq.

    The heap orders items by (scheduled_time, priority, sequence) where:
    - scheduled_time: earliest first (min-heap natural ordering)
    - priority: 1=HIGH, 2=MEDIUM, 3=LOW (lower number = higher priority)
    - sequence: monotonic counter for FIFO tiebreaking
    """

    def __init__(self):
        self._heap: list[HeapItem] = []
        self._lock = threading.Lock()
        self._sequence: int = 0
        self._task_map: dict[str, HeapItem] = {}
        self._active_count: int = 0

    def push(self, task_id: str, scheduled_time: datetime, priority: int) -> None:
        """Push a task onto the heap. O(log n).

        Args:
            task_id: UUID of the task.
            scheduled_time: When the task should execute.
            priority: Numeric priority (1=HIGH, 2=MEDIUM, 3=LOW).
        """
        with self._lock:
            # If this task already exists in the map, mark old entry cancelled
            if task_id in self._task_map:
                old_item = self._task_map[task_id]
                if not old_item.cancelled:
                    old_item.cancelled = True
                    self._active_count -= 1

            item = HeapItem(
                scheduled_time=_ensure_utc(scheduled_time),
                priority=priority,
                sequence=self._sequence,
                task_id=task_id,
            )
            self._sequence += 1
            heapq.heappush(self._heap, item)
            self._task_map[task_id] = item
            self._active_count += 1
            logger.debug(
                "Pushed task %s (time=%s, priority=%d, seq=%d)",
                task_id, scheduled_time, priority, item.sequence,
            )

    def pop(self) -> Optional[HeapItem]:
        """Pop the highest-priority due task. O(log n) amortized.

        Skips cancelled items (lazy deletion). Returns None if heap is empty
        or all remaining items are cancelled.
        """
        with self._lock:
            while self._heap:
                item = heapq.heappop(self._heap)
                if item.cancelled:
                    continue  # Skip lazy-deleted items
                # Remove from task map since it's been consumed
                self._task_map.pop(item.task_id, None)
                self._active_count -= 1
                logger.debug("Popped task %s (time=%s, priority=%d)", item.task_id, item.scheduled_time, item.priority)
                return item
            return None

    def peek(self) -> Optional[HeapItem]:
        """Peek at the next due task without removing it. O(1) best case.

        May need to skip cancelled items at the top, but doesn't remove them.
        Returns None if no active items exist.
        """
        with self._lock:
            # Clean cancelled items from the top
            while self._heap and self._heap[0].cancelled:
                heapq.heappop(self._heap)
            return self._heap[0] if self._heap else None

    def cancel(self, task_id: str) -> bool:
        """Cancel a task via lazy deletion. O(1).

        The item remains in the heap but is marked as cancelled and will be
        skipped when popped. This avoids the O(n) cost of removing an
        arbitrary element from a heap.

        Returns True if the task was found and cancelled, False otherwise.
        """
        with self._lock:
            item = self._task_map.pop(task_id, None)
            if item is not None and not item.cancelled:
                item.cancelled = True
                self._active_count -= 1
                logger.debug("Cancelled task %s (lazy deletion)", task_id)
                return True
            return False

    def get_due_tasks(self, now: datetime) -> list[HeapItem]:
        """Pop all tasks with scheduled_time <= now. O(k log n) where k = due tasks.

        Returns a list of due HeapItems in priority order.
        """
        due_tasks: list[HeapItem] = []
        with self._lock:
            while self._heap:
                # Peek: skip cancelled items at the top
                while self._heap and self._heap[0].cancelled:
                    heapq.heappop(self._heap)
                if not self._heap:
                    break
                # Check if the top item is due
                if self._heap[0].scheduled_time <= now:
                    item = heapq.heappop(self._heap)
                    self._task_map.pop(item.task_id, None)
                    self._active_count -= 1
                    due_tasks.append(item)
                else:
                    break  # All remaining items are in the future
        if due_tasks:
            logger.info("Found %d due tasks", len(due_tasks))
        return due_tasks

    def reload(self, items: list[tuple[str, datetime, int]]) -> None:
        """Rebuild the heap from a list of (task_id, scheduled_time, priority). O(n log n).

        Used during startup to recover pending tasks from the database.
        """
        with self._lock:
            self._heap.clear()
            self._task_map.clear()
            self._active_count = 0
            for task_id, scheduled_time, priority in items:
                item = HeapItem(
                    scheduled_time=_ensure_utc(scheduled_time),
                    priority=priority,
                    sequence=self._sequence,
                    task_id=task_id,
                )
                self._sequence += 1
                heapq.heappush(self._heap, item)
                self._task_map[task_id] = item
                self._active_count += 1
            logger.info("Reloaded %d tasks into heap", self._active_count)

    @property
    def size(self) -> int:
        """Number of active (non-cancelled) items in the heap. O(1)."""
        with self._lock:
            return self._active_count

    @property
    def total_heap_size(self) -> int:
        """Total items including cancelled (shows lazy deletion overhead). O(1)."""
        with self._lock:
            return len(self._heap)
