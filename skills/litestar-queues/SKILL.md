---
name: litestar-queues
description: "Durable Litestar task queue, worker, schedule, and event runtime. Use when configuring QueuePlugin, @task, QueueService, persistent backends, or cloud/broker execution. Don't use for litestar-saq, Celery, or Dramatiq."
license: MIT
user-invocable: false
disable-slash-command: true
---

# litestar-queues

First-party Litestar worker and task-queue runtime for durable task state, schedules, uniqueness, bounded maintenance, external execution dispatch, payload sealing, and live task events.

Keep persistence, execution placement, and wakeups separate: the **queue backend** owns task records, reservations, maintenance locks, and event history; the **execution backend** decides where claimed tasks run (`"local"`, `"immediate"`, Cloud Run, Cloud Tasks, Kafka, Pub/Sub, RabbitMQ, SQS); **worker wakeups** are hints only.

## Rules

- Wire lifecycle, DI, discovery, schedules, workers, and CLI via `QueuePlugin(QueueConfig(...))`. Litestar 3 registers app-scoped named and typed `Provider` bindings for `QueueService` and `QueueEventProducer` (skipping typed aliases if multiple `QueuePlugin`s mount); Litestar 2.25+ keeps `Provide`.
- Inject `NamedDependency[QueueService]` (or `QueueServiceProvider` with Dishka) instead of globals. Use `QueueConfig.provide_service()` in scripts to open, bind, and restore the default service.
- Import backend configs from `.sqlspec`, `.advanced_alchemy` (`SQLAlchemyBackendConfig`), `.redis`, and `.valkey`; Dishka from `.integrations.dishka`; CLI from `.cli`.
- Omit `worker=` when defaults fit (`"external"` for `"immediate"` / self-scheduling backends, `"asgi"` for `"memory"`, `"server"` otherwise). Pass `WorkerConfig` to tune concurrency, `threaded_heartbeat`, `cancel_on_claim_loss`, or `terminal_retention`.
- Set `QueueConfig(retry_backoff=...)` as the default retry delay; `@task` / `Task.using()` override it, `enqueue()` overrides both, and `retry_backoff=0` opts out.
- Opt into `decode_arguments=True` (`QueueConfig` or `@task`) to coerce JSON args to `UUID`, `Enum`, or `msgspec.Struct` (errors raise `NonRetryableError`).
- Never pass `dependency_parameter_names(task)` (e.g., `FromDishka[...]`) to `enqueue()` — raises `TypeError`. Explicit `enqueue()` args override resolver/provider keys; `_task_context` stays authoritative.
- Use one identity (`key` or `unique_by`), never both, and never `unique_until="forever"` without one. Bound hashing with `max_argument_identity_bytes`; clear forever locks with `reset_task_identity(key)`.
- Keep SQLSpec `sqlspec=`, `sqlspec_config=`, and `heartbeat_pool_config=` on primary non-replica, non-tenant pools. Async SQLSpec adapters need `heartbeat_pool_config=` for `threaded_heartbeat=True`.
- Register `ChannelsPlugin(..., arbitrary_channels_allowed=True)` **before** `QueuePlugin`, or set `QueueEventsConfig(channels=False)` for custom sinks only. Never pass unwrapped `MemoryChannelsBackend` under `placement="server"`.
- Guard Cloud Tasks and maintenance routes (`mount_route=False` on producers, or `verify_oidc=True` / `trust_platform_auth=True` / `guards` on consumers). Reuse settings with `QueueMaintenanceConfig.from_cloud_tasks(...)`.
- Dispatch externally outside open DB transactions; treat `QueueDispatchError.committed is True` as persisted for maintenance repair.
- Load `task_modules=(...)` (or `discover_tasks()`) before string enqueueing or schedule sync. Keep persisted args and metadata JSON-serializable.
- Sibling skills (prose only): `litestar` (Channels), `litestar-deployment` (Cloud Run/containers), `litestar-vite` (`createQueueEventStream`).

## Minimal Example

```python
from litestar import Litestar, get, post
from litestar.di import NamedDependency
from litestar.params import FromPath, FromQuery
from sqlspec.adapters.aiosqlite import AiosqliteConfig

from litestar_queues import (
    QueueConfig,
    QueueMaintenanceConfig,
    QueuePlugin,
    QueueService,
    RetryBackoff,
    WorkerConfig,
    task,
)
from litestar_queues.backends.sqlspec import SQLSpecBackendConfig


@task("reports.render", queue="reports", retries=2, timeout=300, unique_by="arguments")
async def render_report(report_id: str) -> dict[str, str]:
    """Render one report record."""
    return {"report_id": report_id, "status": "rendered"}


@post("/reports/{report_id:str}/render")
async def enqueue_report(report_id: FromPath[str], queue_service: NamedDependency[QueueService]) -> dict[str, str]:
    """Enqueue a deduplicated report job."""
    result = await queue_service.enqueue(render_report, report_id)
    return {"task_id": str(result.id), "status": result.status or "queued"}


@get("/reports/jobs")
async def list_report_jobs(
    queue_service: NamedDependency[QueueService], offset: FromQuery[int] = 0
) -> dict[str, object]:
    """Return paginated report jobs with cursor hint."""
    page = await queue_service.list_tasks(queue="reports", limit=25, offset=offset)
    return {"total": page.total, "has_more": page.has_more, "count": len(page.items)}


queue_config = QueueConfig(
    queue_backend=SQLSpecBackendConfig(
        sqlspec_config=AiosqliteConfig(connection_config={"database": "queue.db"}),
        terminal_ttl=30 * 24 * 60 * 60,
    ),
    retry_backoff=RetryBackoff(initial_delay=2.0, multiplier=2.0, max_delay=60.0, jitter=0.2),
    worker=WorkerConfig(placement="external", max_concurrency=4, queues=("reports",)),
    maintenance=QueueMaintenanceConfig(
        stale_after=900,
        terminal_retention=30 * 24 * 60 * 60,
        mount_route=True,
        verify_oidc=True,
        oidc_audience="https://worker.example.run.app/_litestar-queues/maintenance",
    ),
    task_modules=("app.tasks",),
    max_argument_identity_bytes=64 * 1024,
)

app = Litestar(route_handlers=[enqueue_report, list_report_jobs], plugins=[QueuePlugin(queue_config)])
```

## References

| Reference | When to read |
| --- | --- |
| [Storage Backends](references/backends.md) | SQLSpec (`native_uuid_id`, `queue_store_class`, `advisory_lock`, `SKIP LOCKED` heartbeats), Advanced Alchemy, Redis/Valkey (`msgspec`, `terminal_ttl`), `TaskListPage`, and custom backend fencing kwargs |
| [Tasks, Workers, DI, and CLI](references/workers-di-and-tasks.md) | `@task` / `Task.using` / `TaskResult[T]`, `enqueue_many`, `retry_backoff`, `decode_arguments`, `WorkerConfig`, `threaded_heartbeat`, `TaskDependencyGroup`, Dishka, `TaskPayloadProtector`, and `python -m litestar_queues.consumer` |
| [Events, Maintenance, and Namespacing](references/events-and-maintenance.md) | `QueueEventsConfig`, `ChannelsPlugin` ownership, SSE `Last-Event-ID` replay, AsyncAPI metadata, `ObservabilityConfig`, `QueueMaintenanceConfig.from_cloud_tasks`, `on_maintenance_complete`, `namespace=`, and expiry |
| [Execution Backends](references/execution-backends.md) | `"local"`, `"immediate"`, Cloud Run reconciliation & deferred scheduling, Cloud Tasks early deliveries/503/overflow, Kafka, Pub/Sub drain RPCs, RabbitMQ, SQS, and delivery fencing |

## Official Links

- <https://github.com/cofin/litestar-queues>
- <https://pypi.org/project/litestar-queues/>
