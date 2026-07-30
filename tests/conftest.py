"""Shared pytest fixtures for the task scheduler test suite."""

import pytest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models.domain import Priority
from app.repository.sqlite_repo import SQLiteTaskRepository
from app.scheduler.engine import HeapSchedulerEngine
from app.scheduler.worker import WorkerPool
from app.services.task_service import TaskService


@pytest.fixture
def db_engine():
    """In-memory SQLite engine for testing."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def db_session(db_engine):
    """Database session scoped to a single test."""
    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=db_engine
    )
    session = TestingSessionLocal()
    yield session
    session.rollback()
    session.close()


@pytest.fixture
def session_factory(db_engine):
    """Session factory callable for TaskService."""
    return sessionmaker(autocommit=False, autoflush=False, bind=db_engine)


@pytest.fixture
def repo(db_session):
    """SQLiteTaskRepository backed by the test session."""
    return SQLiteTaskRepository(db_session)


@pytest.fixture
def engine():
    """Fresh HeapSchedulerEngine for each test."""
    return HeapSchedulerEngine()


@pytest.fixture
def service(engine, db_engine, session_factory):
    """TaskService wired to in-memory DB and fresh engine."""
    worker = WorkerPool(pool_size=2)
    svc = TaskService(engine, worker, session_factory)
    yield svc
    worker.shutdown(wait=False)


@pytest.fixture
def sample_task_data():
    """Sample valid task creation payload."""
    return {
        "title": "Test Task",
        "priority": "HIGH",
        "scheduled_time": (
            datetime.now(timezone.utc) + timedelta(minutes=5)
        ).isoformat(),
    }
