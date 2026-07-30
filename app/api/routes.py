"""
Task API routes — CRUD and query endpoints.

All business logic is delegated to TaskService.
The API layer only handles HTTP concerns: request parsing,
response formatting, and status codes.
"""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query

from app.models.domain import TaskStatus
from app.models.schemas import TaskCreate, TaskListResponse, TaskResponse, TaskUpdate

logger = logging.getLogger("scheduler.api")

router = APIRouter(prefix="/api/v1/tasks", tags=["Tasks"])


def _get_service():
    """Get the TaskService from the app state. Set during app startup."""
    from app.main import _task_service
    return _task_service


# ---------------------------------------------------------------------------
# CRUD Endpoints
# ---------------------------------------------------------------------------


@router.post("", response_model=TaskResponse, status_code=201)
def create_task(data: TaskCreate):
    """Create a new scheduled task.

    The task is persisted to the database and pushed onto the
    in-memory priority queue for execution.
    """
    service = _get_service()
    task = service.create_task(data)
    return TaskResponse.model_validate(task)


@router.get("/{task_id}", response_model=TaskResponse)
def get_task(task_id: str):
    """Retrieve a task by its UUID."""
    service = _get_service()
    task = service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    return TaskResponse.model_validate(task)


@router.patch("/{task_id}", response_model=TaskResponse)
def update_task(task_id: str, data: TaskUpdate):
    """Update a pending task's title, priority, or scheduled_time.

    Only PENDING tasks can be updated. If priority or scheduled_time
    changes, the task is re-pushed onto the heap with the new values.
    """
    service = _get_service()
    task = service.update_task(task_id, data)
    if task is None:
        raise HTTPException(
            status_code=404,
            detail=f"Task {task_id} not found or not in PENDING status",
        )
    return TaskResponse.model_validate(task)


@router.delete("/{task_id}", response_model=TaskResponse)
def cancel_task(task_id: str):
    """Cancel a pending or failed task.

    The task is marked as CANCELLED in the database and removed
    from the heap via lazy deletion.
    """
    service = _get_service()
    task = service.cancel_task(task_id)
    if task is None:
        raise HTTPException(
            status_code=404,
            detail=f"Task {task_id} not found or cannot be cancelled",
        )
    return TaskResponse.model_validate(task)


# ---------------------------------------------------------------------------
# Query Endpoints
# ---------------------------------------------------------------------------


@router.get("", response_model=TaskListResponse)
def list_tasks(
    status: str = Query(
        default="PENDING",
        description="Filter by status: PENDING, RUNNING, COMPLETED, FAILED, CANCELLED",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    """List tasks filtered by status with simple pagination."""
    # Validate status
    valid_statuses = {s.value for s in TaskStatus}
    if status.upper() not in valid_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Must be one of: {', '.join(valid_statuses)}",
        )

    service = _get_service()
    tasks, total = service.list_tasks_by_status(status.upper(), limit, offset)
    return TaskListResponse(
        tasks=[TaskResponse.model_validate(t) for t in tasks],
        total=total,
    )


# ---------------------------------------------------------------------------
# Manual Trigger
# ---------------------------------------------------------------------------


@router.post("/execute", status_code=200)
def trigger_execution():
    """Manually trigger execution of all due tasks.

    Useful for testing — bypasses the poller interval.
    """
    service = _get_service()
    now = datetime.now(timezone.utc)
    due_items = service._engine.get_due_tasks(now)
    if not due_items:
        return {"message": "No due tasks found", "executed": 0}

    service.dispatch_due_tasks(due_items)
    return {"message": f"Dispatched {len(due_items)} tasks", "executed": len(due_items)}
