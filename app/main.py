"""
FastAPI application entry point.

Uses the lifespan context manager for startup/shutdown:
- Startup: create DB tables, recover tasks from DB, start poller + worker pool.
- Shutdown: stop poller, gracefully shutdown worker pool.
"""

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.scheduler.engine import HeapSchedulerEngine
from app.scheduler.poller import SchedulerPoller
from app.scheduler.worker import WorkerPool
from app.services.task_service import TaskService

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)-20s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("scheduler.main")

# ---------------------------------------------------------------------------
# Global state (initialized during lifespan startup)
# ---------------------------------------------------------------------------

_task_service: TaskService = None  # noqa: assignment
_app_state: dict = {}


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan — startup and shutdown logic.

    Startup:
        1. Create database tables (if they don't exist).
        2. Initialize scheduler engine, worker pool, and task service.
        3. Recover pending/stale tasks from database into the heap.
        4. Start the polling daemon thread.

    Shutdown:
        1. Stop the poller (signals the thread to exit).
        2. Gracefully shutdown the worker pool (waits for in-flight tasks).
    """
    global _task_service, _app_state

    logger.info("=" * 60)
    logger.info("Starting Priority-Based Task Scheduler")
    logger.info("=" * 60)

    # 1. Create tables
    Base.metadata.create_all(bind=engine)
    logger.info("Database tables created")

    # 2. Initialize components
    scheduler_engine = HeapSchedulerEngine()
    worker_pool = WorkerPool(pool_size=settings.WORKER_POOL_SIZE)
    _task_service = TaskService(
        engine=scheduler_engine,
        worker=worker_pool,
        session_factory=SessionLocal,
    )

    # 3. Recover tasks from database
    recovered = _task_service.recover_tasks()
    logger.info("Recovered %d tasks from database", recovered)

    # 4. Start poller
    poller = SchedulerPoller(
        engine=scheduler_engine,
        dispatch_callback=_task_service.dispatch_due_tasks,
    )
    poller.start()

    # Track state for health endpoint
    _app_state = {
        "start_time": time.time(),
        "poller_running": True,
        "worker_active": True,
    }

    logger.info("Scheduler is ready — accepting requests")
    logger.info("=" * 60)

    yield  # App is running

    # Shutdown
    logger.info("=" * 60)
    logger.info("Shutting down scheduler...")

    _app_state["poller_running"] = False
    _app_state["worker_active"] = False

    poller.stop()
    worker_pool.shutdown(wait=True)

    logger.info("Shutdown complete")
    logger.info("=" * 60)


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Priority-Based Task Scheduler",
    description=(
        "A production-inspired task scheduler using heapq-based priority queue, "
        "ThreadPoolExecutor, retry with exponential backoff, and repository pattern."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# Register routers
from app.api.health import router as health_router  # noqa: E402
from app.api.routes import router as tasks_router  # noqa: E402

app.include_router(tasks_router)
app.include_router(health_router)
