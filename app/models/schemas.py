"""
Pydantic schemas for API request validation and response serialization.

Separates input (TaskCreate, TaskUpdate) from output (TaskResponse)
to enforce clean API contracts.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.models.domain import Priority, TaskStatus


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------

class TaskCreate(BaseModel):
    """Schema for creating a new task."""

    title: str = Field(..., min_length=1, max_length=255, description="Task title")
    priority: Priority = Field(default=Priority.MEDIUM, description="Task priority")
    scheduled_time: datetime = Field(..., description="When the task should execute (UTC)")
    max_retry: int = Field(default=3, ge=0, le=10, description="Max retry attempts")


class TaskUpdate(BaseModel):
    """Schema for updating an existing task. All fields optional."""

    title: Optional[str] = Field(None, min_length=1, max_length=255)
    priority: Optional[Priority] = None
    scheduled_time: Optional[datetime] = None
    max_retry: Optional[int] = Field(None, ge=0, le=10)


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------

class TaskResponse(BaseModel):
    """Full task representation returned by the API."""

    task_id: str
    title: str
    priority: Priority
    scheduled_time: datetime
    status: TaskStatus
    retry_count: int
    max_retry: int
    created_at: datetime
    updated_at: datetime
    result: Optional[str] = None
    error_message: Optional[str] = None

    class Config:
        from_attributes = True


class TaskListResponse(BaseModel):
    """Paginated list of tasks."""

    tasks: list[TaskResponse]
    total: int


class MetricsResponse(BaseModel):
    """Scheduler metrics."""

    queue_size: int
    tasks_pending: int
    tasks_running: int
    tasks_completed: int
    tasks_failed: int
    tasks_cancelled: int
    success_rate: float = Field(description="completed / (completed + failed), 0.0 if none")


class HealthResponse(BaseModel):
    """Health check response."""

    status: str
    scheduler_running: bool
    worker_pool_active: bool
    uptime_seconds: float
