"""
Health and metrics endpoints.

/health — basic liveness check for Docker/K8s health probes.
/metrics — scheduler observability: queue size, counts, success rate.
"""

from fastapi import APIRouter

from app.models.schemas import HealthResponse, MetricsResponse

router = APIRouter(tags=["Health & Metrics"])


def _get_service():
    """Get the TaskService from the app state."""
    from app.main import _task_service
    return _task_service


def _get_app_state():
    """Get app startup metadata."""
    from app.main import _app_state
    return _app_state


@router.get("/health", response_model=HealthResponse)
def health_check():
    """Basic health check endpoint.

    Returns scheduler and worker pool status. Used by container
    orchestrators (Docker, K8s) for liveness probes.
    """
    import time

    state = _get_app_state()
    uptime = time.time() - state.get("start_time", time.time())

    return HealthResponse(
        status="healthy",
        scheduler_running=state.get("poller_running", False),
        worker_pool_active=state.get("worker_active", False),
        uptime_seconds=round(uptime, 2),
    )


@router.get("/metrics", response_model=MetricsResponse)
def get_metrics():
    """Scheduler metrics for monitoring.

    Returns task counts by status, heap queue size, and success rate.
    In production, these would feed into Prometheus/CloudWatch/Datadog.
    """
    service = _get_service()
    metrics = service.get_metrics()
    return MetricsResponse(**metrics)
