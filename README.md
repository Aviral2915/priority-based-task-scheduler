# Priority-Based Task Scheduler

![Python](https://img.shields.io/badge/Python-3.11-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.103.0-009688.svg)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-red.svg)
![Docker](https://img.shields.io/badge/Docker-Supported-blue.svg)

A high-performance, resilient background task scheduler built in Python. This project utilizes FastAPI for the REST interface, a Priority Queue (Min-Heap) for O(log n) task scheduling, and an asynchronous worker pool for concurrent execution. 

Designed with reliability in mind, it features exponential backoff for failed tasks, graceful shutdown, and crash recovery.

## Architecture

```mermaid
flowchart TD
    Client[Client] -->|REST API| API(FastAPI Application)
    
    subgraph Core System
        API --> TaskService[Task Service]
        TaskService --> TaskRepo[(SQLite Database)]
        TaskService --> HeapScheduler[Heap Scheduler Engine]
    end

    subgraph Execution Engine
        HeapScheduler --> Poller[Poller Thread]
        Poller --> WorkerPool(ThreadPoolExecutor)
        WorkerPool --> |Updates Status| TaskRepo
    end
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/v1/tasks` | Create and schedule a new task. |
| `GET` | `/api/v1/tasks/{id}` | Retrieve details of a specific task by ID. |
| `PATCH` | `/api/v1/tasks/{id}` | Update task details (e.g., reschedule, change priority). |
| `DELETE`| `/api/v1/tasks/{id}` | Cancel a scheduled or pending task. |
| `GET` | `/api/v1/tasks` | List tasks (supports filtering by `status`). |
| `POST` | `/api/v1/tasks/execute`| Manually trigger execution of a task. |
| `GET` | `/health` | API and background engine health check. |
| `GET` | `/metrics` | Retrieve scheduler metrics (queue size, executed tasks, etc). |

## Time Complexity

Our scheduling engine relies on `heapq` to maintain high performance.

| Operation | Complexity | Note |
|-----------|------------|------|
| **Schedule Task** | O(log N) | Pushing into the min-heap. |
| **Execute Task** | O(log N) | Popping from the min-heap. |
| **Check Next Task** | O(1) | Peeking at the root of the heap. |
| **Cancel Task** | O(1) | Lazy deletion (marking as cancelled in O(1) lookup). |
| **Crash Recovery** | O(N log N)| Rebuilding the heap on startup from the DB. |

## Design Decisions & Trade-offs

* **Min-Heap vs. Sorting**: We use a min-heap instead of maintaining a sorted list to prevent O(N log N) sorting penalties every time a task is added. A composite tuple `(scheduled_time, priority, sequence)` handles tie-breakers perfectly.
* **Lazy Deletion**: Instead of scanning the heap to remove a cancelled task (which takes O(N)), we update the task status in O(1) time and simply ignore it when it pops off the top of the heap.
* **Thread Safety**: Handled via localized `threading.Lock` on heap operations and ensuring a dedicated SQLAlchemy session is instantiated per thread/operation to avoid cross-thread DB pollution.
* **Crash Recovery**: On application start, the engine queries the SQLite DB for any `PENDING` or `RUNNING` tasks and re-loads them into the heap, ensuring zero dropped tasks across restarts.

## Quick Start

### Local Setup
```bash
# 1. Clone and enter directory
cd task_scheduler

# 2. Install requirements
pip install -r requirements.txt

# 3. Run the application
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### Docker
```bash
# Build the image
docker build -t task-scheduler .

# Run the container
docker run -p 8000:8000 task-scheduler
```

## Running Tests
We use `pytest` for the testing suite.
```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=app
```

## Future Improvements

* **Horizontal Scaling**: Migrate the in-memory heap to Redis Sorted Sets and use PostgreSQL to support multiple load-balanced scheduler instances.
* **Real-time Notifications**: Implement WebSockets to stream task execution logs and status changes back to the client.
* **Advanced Routing**: Route specific task types to designated queues or worker types.
