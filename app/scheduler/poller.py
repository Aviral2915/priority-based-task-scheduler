"""
SchedulerPoller — daemon thread that periodically wakes the scheduler.

This is NOT the scheduling logic itself — it simply calls
engine.get_due_tasks() at a fixed interval and dispatches results
to the worker pool. The actual priority ordering is handled by the heap.

Uses threading.Event for clean, responsive shutdown instead of a
blocking sleep that can't be interrupted.
"""

import logging
import threading
from datetime import datetime, timezone

from app.config import settings

logger = logging.getLogger("scheduler.poller")


class SchedulerPoller:
    """Daemon thread that periodically polls the scheduler engine for due tasks.

    The poller does NOT decide execution order — that's the engine's job.
    It simply provides the clock tick that drives execution.
    """

    def __init__(self, engine, dispatch_callback: callable):
        """
        Args:
            engine: HeapSchedulerEngine instance to poll.
            dispatch_callback: Called with list[HeapItem] when due tasks are found.
                               Typically TaskService.execute_due_tasks.
        """
        self._engine = engine
        self._dispatch = dispatch_callback
        self._interval = settings.POLL_INTERVAL_SECONDS
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start the polling daemon thread."""
        if self._thread is not None and self._thread.is_alive():
            logger.warning("Poller is already running")
            return

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop,
            name="scheduler-poller",
            daemon=True,
        )
        self._thread.start()
        logger.info(
            "SchedulerPoller started (interval=%ds)", self._interval
        )

    def _poll_loop(self) -> None:
        """Main polling loop. Runs until stop_event is set."""
        while not self._stop_event.is_set():
            try:
                now = datetime.now(timezone.utc)
                due_tasks = self._engine.get_due_tasks(now)
                if due_tasks:
                    logger.info("Poller found %d due tasks", len(due_tasks))
                    self._dispatch(due_tasks)
            except Exception:
                logger.exception("Error in poller loop")

            # Wait for interval OR until stop event — whichever comes first.
            # This makes shutdown responsive (no stuck sleeping thread).
            self._stop_event.wait(timeout=self._interval)

    def stop(self) -> None:
        """Signal the poller to stop and wait for the thread to finish."""
        logger.info("Stopping SchedulerPoller...")
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            logger.info("SchedulerPoller stopped")

    @property
    def is_running(self) -> bool:
        """Whether the poller thread is alive."""
        return self._thread is not None and self._thread.is_alive()
