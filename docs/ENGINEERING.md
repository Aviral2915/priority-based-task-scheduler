# Engineering Rationale

This document outlines the architectural decisions, trade-offs, and design patterns employed in the Priority-Based Task Scheduler. It serves to provide a deep technical context for the implementation.

## 1. Why Priority Queue & Heap vs. Sorting?

The core problem of task scheduling requires continuously fetching the "most due" and "highest priority" task. 
* **Sorting (O(n log n))**: Repeatedly sorting a list of tasks as new tasks arrive or become due is prohibitively expensive, especially at high throughput.
* **Min-Heap (Priority Queue)**: A heap naturally maintains the minimum element (the most urgent task) at the root. Inserting a task or removing the most urgent task takes logarithmic time, while peeking at the next task is constant time.

We use Python's built-in `heapq` module to maintain a min-heap based on a composite key tuple: `(scheduled_time, priority, sequence)`. The `sequence` guarantees FIFO ordering for tasks with identical scheduled times and priorities, preventing heap comparison errors on custom task objects.

## 2. Time Complexity

| Operation | Complexity | Description |
|-----------|------------|-------------|
| **Push** (Schedule) | O(log N) | Heap insertion. |
| **Pop** (Execute) | O(log N) | Extracting the minimum element and re-heapifying. Amortized. |
| **Peek** (Check Due) | O(1) | Root of the min-heap. |
| **Cancel** | O(1) | Lazy deletion. We mark the task as cancelled in the dictionary/DB and ignore it when it pops. |
| **Get Due** | O(k log N) | Extracting $k$ tasks that are currently due. |
| **Reload** | O(N log N) | Loading $N$ pending tasks from DB into the heap during crash recovery. |

*Note: N is the number of active/pending tasks in the heap.*

## 3. Failure Handling Strategy

Resilience is built-in via automatic retries with exponential backoff:
* **Retry Mechanism**: A failing task is placed back into the scheduler.
* **Exponential Backoff**: Rescheduled time = `current_time + (base_delay * 2^retry_count)`. This prevents overwhelming the system during downstream outages.
* **Max Retries**: Tasks exceeding a predefined maximum retry limit are marked as `FAILED` and removed from the active loop.

## 4. Concurrency, Thread Safety & Race Conditions

* **Lock Granularity**: A `threading.Lock` protects the heap state. Operations mutating the heap (push, pop) acquire this lock. 
* **Session-per-Operation**: Database race conditions are mitigated by using a new SQLAlchemy session for every discrete operation (or using session context managers), avoiding cross-thread session leakage.
* **ThreadPoolExecutor**: We use Python's `ThreadPoolExecutor` for the worker pool. It limits the number of concurrent task executions, providing predictable memory/CPU usage.
* **Daemon Threads**: The background poller thread runs as a daemon. During a graceful shutdown, a `threading.Event()` is set, and the executor calls `shutdown(wait=True)` to allow running tasks to complete.

## 5. Scalability Analysis

* **Vertical Scaling**: The current architecture scales vertically well. The worker pool size (`max_workers`) can be adjusted based on the CPU/IO bounds of the tasks. 
* **Horizontal Scaling Limitations**: The in-memory `heapq` and embedded SQLite limit horizontal scalability. Multiple instances would not share the same heap and could result in duplicate executions.
* **Path to Horizontal Scaling**: 
    1. **Database Migration**: Move from SQLite to PostgreSQL.
    2. **Shared State**: Replace the in-memory heap with Redis (e.g., Sorted Sets for scheduling).
    3. **Distributed Locking**: Implement Redis/PostgreSQL advisory locks to prevent multiple nodes from fetching the same task.

## 6. Database Indexing Strategy

To optimize database queries (especially during crash recovery and status polling), the following composite index is crucial:
* **Index**: `(status, scheduled_time)`
* **Rationale**: The most frequent query is fetching tasks where `status = PENDING` and `scheduled_time <= NOW()`. This composite index allows the database to instantly locate pending tasks ordered by their schedule time.

## 7. Future Improvements

* **Redis-Backed Heap**: For horizontal scalability and persistence of the queue state.
* **PostgreSQL / MySQL**: Moving away from SQLite for higher concurrency write throughput and row-level locking (`SELECT ... FOR UPDATE`).
* **Celery / Temporal**: Migrating to dedicated robust worker frameworks if the execution logic becomes highly complex.
* **WebSocket/SSE Notifications**: Providing real-time execution status updates to the client.
* **Event Sourcing**: Storing a complete audit log of task state transitions for debugging and compliance.
