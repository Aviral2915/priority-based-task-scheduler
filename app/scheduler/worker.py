"""
WorkerPool — manages a bounded thread pool for executing tasks.

Uses concurrent.futures.ThreadPoolExecutor for bounded parallelism.
Handles task execution, status updates, retry logic with exponential backoff,
and graceful shutdown.
"""

import logging
import random
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from app.config import settings

logger = logging.getLogger("scheduler.worker")


class WorkerPool:
    """Bounded thread pool for task execution with retry support.

    Why ThreadPoolExecutor?
        - Bounded concurrency prevents resource exhaustion.
        - Built-in Future API for tracking completion.
        - clean shutdown(wait=True) lets in-flight tasks finish.
    """

    def __init__(self, pool_size: int | None = None):
        self._pool_size = pool_size or settings.WORKER_POOL_SIZE
        self._executor = ThreadPoolExecutor(
            max_workers=self._pool_size,
            thread_name_prefix="task-worker",
        )
        self._active = True
        logger.info("WorkerPool initialized with %d workers", self._pool_size)

    def submit(
        self,
        task_id: str,
        on_success: callable,
        on_failure: callable,
    ) -> None:
        """Submit a task for execution in the thread pool.

        Args:
            task_id: UUID of the task to execute.
            on_success: Callback(task_id) on successful execution.
            on_failure: Callback(task_id, error_message) on failure.
        """
        if not self._active:
            logger.warning("WorkerPool is shutting down, rejecting task %s", task_id)
            return
        self._executor.submit(self._execute_task, task_id, on_success, on_failure)

    def _execute_task(
        self,
        task_id: str,
        on_success: callable,
        on_failure: callable,
    ) -> None:
        """Execute a single task within a worker thread.

        Simulates work with a short sleep. In a real system, this would
        invoke the actual task logic (HTTP call, computation, etc.).
        """
        logger.info("Worker executing task %s", task_id)
        try:
            # Simulate task work (0.1-0.5 seconds)
            work_duration = random.uniform(0.1, 0.5)
            time.sleep(work_duration)

            # Simulate occasional failures (10% failure rate for demo)
            if random.random() < 0.1:
                raise RuntimeError(f"Simulated transient failure for task {task_id}")

            on_success(task_id)
            logger.info("Task %s completed successfully (%.2fs)", task_id, work_duration)

        except Exception as e:
            error_msg = str(e)
            logger.warning("Task %s failed: %s", task_id, error_msg)
            on_failure(task_id, error_msg)

    def shutdown(self, wait: bool = True) -> None:
        """Gracefully shut down the worker pool.

        Args:
            wait: If True, block until all submitted tasks complete.
                  This ensures no task is abandoned mid-execution.
        """
        self._active = False
        logger.info("Shutting down WorkerPool (wait=%s)...", wait)
        self._executor.shutdown(wait=wait)
        logger.info("WorkerPool shutdown complete")

    @property
    def is_active(self) -> bool:
        """Whether the pool is accepting new tasks."""
        return self._active

    @property
    def pool_size(self) -> int:
        """Configured number of worker threads."""
        return self._pool_size


def calculate_backoff_delay(retry_count: int, base_delay: int | None = None) -> timedelta:
    """Calculate exponential backoff delay for retry scheduling.

    Formula: base_delay × 2^retry_count
    Example: base=2s → delays of 2s, 4s, 8s, 16s, 32s...

    Why exponential backoff?
        Prevents thundering herd — if a downstream service is overloaded,
        linear retries would pile up requests. Exponential spacing gives
        the system time to recover.

    Args:
        retry_count: Number of retries so far (0-indexed).
        base_delay: Base delay in seconds (default from config).

    Returns:
        timedelta for the next retry.
    """
    base = base_delay or settings.RETRY_BASE_DELAY_SECONDS
    delay_seconds = base * (2 ** retry_count)
    return timedelta(seconds=delay_seconds)
