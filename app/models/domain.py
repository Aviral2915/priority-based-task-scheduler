"""
Domain models: enums, constants, and the HeapItem dataclass.

These are pure domain objects with no database or API coupling.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class Priority(str, Enum):
    """Task priority levels.

    Numeric values are used for heap ordering (lower = higher priority).
    """

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


# Mapping for heap comparison — lower value = higher priority
PRIORITY_WEIGHT: dict[Priority, int] = {
    Priority.HIGH: 1,
    Priority.MEDIUM: 2,
    Priority.LOW: 3,
}


class TaskStatus(str, Enum):
    """Task lifecycle status."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass(order=True)
class HeapItem:
    """Comparable item for min-heap ordering.

    Sort order: scheduled_time → priority (1=HIGH, 2=MED, 3=LOW) → sequence (FIFO).

    Fields marked compare=False are excluded from tuple comparison,
    ensuring only the three sort keys determine ordering.
    """

    scheduled_time: datetime
    priority: int
    sequence: int
    task_id: str = field(compare=False)
    cancelled: bool = field(default=False, compare=False)
