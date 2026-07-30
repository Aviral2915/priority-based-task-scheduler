"""Integration tests for the FastAPI endpoints.

Uses TestClient with an in-memory SQLite database. Creates a separate
FastAPI app without the production lifespan (no poller, no recovery)
to avoid side effects during testing.
"""

import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main as main_module
from app.api.health import router as health_router
from app.api.routes import router as tasks_router
from app.database import Base
from app.models.domain import TaskStatus
from app.scheduler.engine import HeapSchedulerEngine
from app.scheduler.worker import WorkerPool
from app.services.task_service import TaskService


@pytest.fixture
def client():
    """TestClient with a test-only FastAPI app (no lifespan/poller).

    Patches app.main._task_service and _app_state so the route handlers
    (which import from app.main) see the test service.
    """
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=test_engine)
    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=test_engine
    )

    scheduler_engine = HeapSchedulerEngine()
    worker = WorkerPool(pool_size=2)
    test_service = TaskService(scheduler_engine, worker, TestingSessionLocal)

    # Patch the globals that route handlers import
    original_service = main_module._task_service
    original_state = main_module._app_state

    main_module._task_service = test_service
    main_module._app_state = {
        "start_time": time.time(),
        "poller_running": True,
        "worker_active": True,
    }

    # Build a lightweight test app (no lifespan = no poller/recovery)
    test_app = FastAPI()
    test_app.include_router(tasks_router)
    test_app.include_router(health_router)

    with TestClient(test_app, raise_server_exceptions=True) as c:
        yield c

    # Restore
    main_module._task_service = original_service
    main_module._app_state = original_state
    worker.shutdown(wait=False)
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def task_payload():
    return {
        "title": "API Test Task",
        "priority": "HIGH",
        "scheduled_time": (
            datetime.now(timezone.utc) + timedelta(minutes=5)
        ).isoformat(),
    }


# ---------------------------------------------------------------------------
# Task CRUD
# ---------------------------------------------------------------------------


def test_create_task_endpoint(client, task_payload):
    resp = client.post("/api/v1/tasks", json=task_payload)
    assert resp.status_code == 201
    data = resp.json()
    assert data["title"] == task_payload["title"]
    assert data["priority"] == "HIGH"
    assert data["status"] == "PENDING"
    assert "task_id" in data


def test_get_task_endpoint(client, task_payload):
    create_resp = client.post("/api/v1/tasks", json=task_payload)
    task_id = create_resp.json()["task_id"]

    resp = client.get(f"/api/v1/tasks/{task_id}")
    assert resp.status_code == 200
    assert resp.json()["task_id"] == task_id


def test_get_task_not_found(client):
    resp = client.get(f"/api/v1/tasks/{uuid.uuid4()}")
    assert resp.status_code == 404


def test_update_task_endpoint(client, task_payload):
    create_resp = client.post("/api/v1/tasks", json=task_payload)
    task_id = create_resp.json()["task_id"]

    resp = client.patch(f"/api/v1/tasks/{task_id}", json={"priority": "LOW"})
    assert resp.status_code == 200
    assert resp.json()["priority"] == "LOW"


def test_cancel_task_endpoint(client, task_payload):
    create_resp = client.post("/api/v1/tasks", json=task_payload)
    task_id = create_resp.json()["task_id"]

    resp = client.delete(f"/api/v1/tasks/{task_id}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "CANCELLED"


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------


def test_list_tasks_by_status(client, task_payload):
    client.post("/api/v1/tasks", json=task_payload)

    resp = client.get("/api/v1/tasks?status=PENDING")
    assert resp.status_code == 200
    data = resp.json()
    assert "tasks" in data
    assert data["total"] >= 1


def test_list_tasks_invalid_status(client):
    resp = client.get("/api/v1/tasks?status=INVALID_STATUS")
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# Health & Metrics
# ---------------------------------------------------------------------------


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert "uptime_seconds" in data


def test_metrics_endpoint(client, task_payload):
    client.post("/api/v1/tasks", json=task_payload)

    resp = client.get("/metrics")
    assert resp.status_code == 200
    data = resp.json()
    assert "queue_size" in data
    assert "tasks_pending" in data
    assert "success_rate" in data


# ---------------------------------------------------------------------------
# Manual Trigger
# ---------------------------------------------------------------------------


def test_trigger_execution(client):
    """Trigger with no due tasks — should return 0 executed."""
    resp = client.post("/api/v1/tasks/execute")
    assert resp.status_code == 200
    assert resp.json()["executed"] == 0


def test_trigger_execution_with_due_task(client):
    """Create a task in the past, trigger, verify it dispatches."""
    payload = {
        "title": "Due Task",
        "priority": "HIGH",
        "scheduled_time": (
            datetime.now(timezone.utc) - timedelta(minutes=1)
        ).isoformat(),
    }
    client.post("/api/v1/tasks", json=payload)

    resp = client.post("/api/v1/tasks/execute")
    assert resp.status_code == 200
    assert resp.json()["executed"] == 1
