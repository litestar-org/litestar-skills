---
name: litestar-queues
description: "Use when working with litestar_queues, QueuePlugin, QueueConfig, WorkerConfig, QueueService, TaskListPage, @task, QueuedBackgroundTask, QueueEventsConfig, QueueMaintenanceConfig, SQLSpecBackendConfig, SQLAlchemyBackendConfig, CloudTasksExecutionConfig, CloudRunExecutionConfig, TaskPayloadProtector, threaded_heartbeat, or maintenance_coordination. Not for litestar-saq, Celery, or Dramatiq."
---

# litestar-queues

`litestar-queues` 0.17.0 is the first-party Litestar worker and task-queue runtime (`litestar>=2.25.0`) for durable task state, worker lifecycles, schedules, uniqueness, bounded maintenance, external execution dispatch, payload sealing, and live task events.

Keep persistence and placement separate:

- A **queue backend** owns task records, uniqueness reservations, maintenance coordination, and optional event history.
- An **execution backend** decides where a claimed task runs (`"local"`, `"immediate"`, Cloud Tasks, Cloud Run Jobs, Kafka, Pub/Sub, RabbitMQ, SQS).
- **Worker wakeups** are delivery hints only; persisted queue records remain the source of truth.

## Code Style Rules

- Wire lifecycle, DI, task discovery, schedules, workers, and CLI commands through `QueuePlugin(QueueConfig(...))`.
- Put worker settings under `QueueConfig(worker=WorkerConfig(...))`; inject `NamedDependency[QueueService]` in handlers (or `QueueServiceProvider` when using Dishka) instead of module globals.
- Import core types (`QueuePlugin`, `QueueConfig`, `WorkerConfig`, `QueueService`, `TaskListPage`, `QueueMaintenanceConfig`, `TaskPayloadProtector`, `FinalFailureHandler`, `build_maintenance_route`, `task`) from `litestar_queues`; import backend configs from `.sqlspec`, `.advanced_alchemy`, `.redis`, or `.valkey`, and Dishka providers from `litestar_queues.integrations.dishka`.
- Keep persisted task arguments and metadata JSON-serializable; pass stable entity IDs rather than large payloads.

## Quick Reference

### Minimal Plugin Setup

`QueueConfig()` defaults to `queue_backend="ephemeral"` (private per-invocation SQLite), `execution_backend="local"`, and `WorkerConfig(placement="server")`. Process-local `"memory"` storage requires a shared-process placement:

```python
from litestar import Litestar
from litestar_queues import QueueConfig, QueuePlugin, WorkerConfig

dev_app = Litestar(plugins=[QueuePlugin(QueueConfig())])
memory_config = QueueConfig(queue_backend="memory", worker=WorkerConfig(placement="asgi"))
```

Incompatible storage, execution, and placement combinations fail fast at startup.

### Tasks, Enqueueing, Uniqueness, and Cancellation

```python
from datetime import timedelta

from litestar_queues import QueueEventActor, QueueService, RetryBackoff, job_cancelled, non_retryable, task


@task(
    "reports.render",
    queue="reports",
    priority=10,
    retries=3,
    retry_backoff=RetryBackoff(initial_delay=2.0, multiplier=2.0, max_delay=60.0),
    timeout=120,
    expires_in=timedelta(minutes=30),
    unique_by="arguments",
    unique_until="terminal",
    actor=QueueEventActor(type="service", id="reports-worker", name="Reports Worker"),
)
async def render_report(report_id: str, *, format: str = "pdf") -> str:
    """Render a report or abort retries on permanent input errors."""
    if report_id == "invalid":
        non_retryable("Report ID does not exist")
    return f"{report_id}.{format}"


@task("reports.refresh", interval=timedelta(minutes=15), jitter=30, retries=2)
async def refresh_reports() -> None:
    """Periodically refresh report summaries."""


async def queue_report(queue_service: QueueService, report_id: str) -> str:
    """Enqueue a report task with runtime overrides and wait briefly."""
    result = await queue_service.enqueue(render_report, report_id, timeout=600, metadata={"origin": "api"})
    await result.wait(timeout=30)
    return result.status or "unknown"
```

- Decorated callables also support `await render_report.enqueue(report_id)` and `await render_report.using(priority=20, run_after=60).enqueue(report_id)`.
- Identity precedence: explicit enqueue `key` > `@task(key=...)` > `unique_by="task"` > `unique_by="arguments"` > none. Do not combine `key` with `unique_by`, or set `unique_until="forever"` without an identity; bound argument hashing with `QueueConfig(max_argument_identity_bytes=...)`. Release forever reservations via `await queue_service.reset_task_identity(effective_key)`.
- Catch `QueueDispatchError` on external execution backends; when `exc.committed is True`, the record (`exc.task_id`) is already committed in SQL for maintenance repair.
- Use `non_retryable("...")` / `NonRetryableError` to skip retries, `job_cancelled("...")` / `JobCancelledError` for cooperative cancellation, `on_final_failure` (`FinalFailureHandler`, on `@task` or `.using(...)`) for terminal failure hooks (retry exhaustion or `non_retryable`), `resident_only=True` (`@task` / `ScheduleConfig`) to restrict recurring schedules to resident workers, and `await queue_service.cancel_task(task_id, include_running=True)` to cancel active remote executions first.
- Seal sensitive task kwargs at rest with `QueueConfig(payload_protector=...)` implementing `TaskPayloadProtector` (`seal` / `unseal`, sync or async).
- Explicit positional and keyword `enqueue()` arguments take precedence over `task_dependency_resolver` and `task_dependency_provider` keys, while `_task_context` stays authoritative. Parameters declared by `dependency_parameter_names(task)` (such as `FromDishka[...]`) are excluded from stored payloads and `unique_by="arguments"` identity and raise `TypeError` if passed to `enqueue()`.
- Discover task modules before string enqueueing or schedule sync via `task_modules=(...)`, `discover_tasks(...)`, or `AutowirePlugin`.

### Worker Placement, Lifespans, DI, and CLI

- **Placement (`WorkerConfig.placement`)**: `"server"` (CLI server lifespan; requires concrete `CLIPlugin` inheritance), `"asgi"` (each ASGI worker), `"external"` (`litestar queues run` / `run-consumer` / push consumers).
- **`WorkerConfig`**: `cancel_on_claim_loss=True`, `threaded_heartbeat=False` (dedicated daemon heartbeat thread; supported on `InMemoryQueueBackend`, `EphemeralQueueBackend`, and `SQLSpecQueueBackend`), `expiry_check_interval=60.0`, `terminal_retention=None` (inherits backend `terminal_ttl`), `terminal_check_interval=300.0`, `run_app_lifespan=True`.
- **Standalone lifespans & runtime checks**: `QueuePlugin.open_worker_service(app)` and `QueuePlugin.standalone_app_lifespan(app)` wrap standalone workers, consumers, and maintenance runners in `app.lifespan()`. `QueuePlugin.get_running_service()` returns the active worker or app service, and `QueueService.is_open` reports startup completion.
- **DI, error sanitization & role factories**: Install `litestar-queues[dishka]` (`dishka>=1.10.1,<2`) for `DishkaTaskDependencyProvider` (auto-binds `app.state["dishka_container"]` via `bind_app_state` / `unbind_app_state` on `QueuePlugin` startup/shutdown) and `QueueServiceProvider`. See [Backends, Worker Configuration, Events, and Maintenance](references/backends-and-events.md).

```bash
LITESTAR_APP=app:app litestar queues run --queue default --max-concurrency 4 --drain-timeout 60
LITESTAR_APP=app:app litestar queues run-consumer --backend sqs --max-concurrency 4 --drain-timeout 60
LITESTAR_APP=app:app litestar queues status --json
LITESTAR_APP=app:app litestar queues list --status queued --json
LITESTAR_APP=app:app litestar queues run-maintenance --json
```

### Backend Selection

| Need / Stack | Queue Backend (`QueueConfig.queue_backend`) | Import |
| --- | --- | --- |
| Dev & single-process default | `"ephemeral"` | Core package (`sqlite3`) |
| Same-process unit tests | `"memory"` (`InMemoryQueueBackend`) | Core package (`litestar_queues`) |
| SQLSpec SQL persistence | `SQLSpecBackendConfig(...)` | `litestar_queues.backends.sqlspec` |
| Advanced Alchemy | `SQLAlchemyBackendConfig(...)` | `litestar_queues.backends.advanced_alchemy` |
| Redis / Valkey | `RedisBackendConfig(...)` / `ValkeyBackendConfig(...)` | `litestar_queues.backends.redis` / `.valkey` |

Execution backends (`QueueConfig.execution_backend`): `"local"` (default), `"immediate"`, `CloudRunExecutionConfig`, `CloudTasksExecutionConfig`, `KafkaExecutionConfig`, `PubSubExecutionConfig`, `RabbitMQExecutionConfig`, `SqsExecutionConfig`. See [Execution Backends](references/execution-backends.md).

### Persistent Backends, Events, Maintenance, and Pagination

- **SQLSpec (`SQLSpecBackendConfig`)**: Validates primary read-write pools via `validate_queue_sqlspec_config` on `sqlspec=`, `sqlspec_config=`, and `heartbeat_pool_config=` (required when `WorkerConfig(threaded_heartbeat=True)` runs on an async SQLSpec adapter). Supports `maintenance_coordination="table" | "advisory_lock"` (PostgreSQL `asyncpg`/`psycopg`/`psqlpy`; `"advisory_lock"` skips `queue_maintenance` DDL), `terminal_ttl` (CockroachDB / Cloud Spanner), `migration_mode="reconcile"`, and `worker_wakeups=None` for Cloud Tasks.
- **Advanced Alchemy / Redis / Valkey**: See [Backends, Worker Configuration, Events, and Maintenance](references/backends-and-events.md) for `SQLAlchemyBackendConfig` mixins, `RedisBackendConfig`, and `ValkeyBackendConfig`.
- **Live SSE/WS Events & Channels ownership**: Register `ChannelsPlugin(backend=..., arbitrary_channels_allowed=True)` **before** `QueuePlugin` so lifespan exits in valid LIFO order. All 10 stream handlers (5 WS + 5 SSE, returning `ServerSentEvent`) carry lazy `@asyncapi_message` metadata (`litestar_queues.typing.ASYNCAPI_INSTALLED`). Unwrapped `MemoryChannelsBackend` instances are rejected under `placement="server"`.
- **Pagination (`TaskListPage`)**: `await queue_service.list_tasks(...) -> TaskListPage` exposes `items`, `limit`, `offset`, `total`, and `has_more`.
- **Cloud Tasks, Cloud Run & HTTP Maintenance**: Set `CloudTasksExecutionConfig(mount_route=False)` on producers and `verify_oidc=True` (or `trust_platform_auth=True`) on private consumers; configure `overflow_execution_backend` / `overflow_profiles` to spill long jobs automatically, and `CloudRunExecutionConfig(deferred_scheduler="cloudtasks")` for 30-day delayed Cloud Run Job wakeups. Both `CloudTasksExecutionConfig.opt` and `QueueMaintenanceConfig.opt` merge custom route metadata over `{"exclude_from_csrf": True, "exclude_from_auth": True}`.
- **One-shot & background**: `litestar queues run-task` runs one persisted record (Cloud Run Jobs); `QueuedBackgroundTask(...)` enqueues after an HTTP `Response`.

<workflow>

## Workflow

1. **Select backends**: Pick `"memory"` for tests or SQLSpec / Advanced Alchemy / Redis / Valkey for persistence, plus `"local"` / broker / Cloud Tasks / Cloud Run for execution.
2. **Validate primary SQLSpec configs**: Ensure `sqlspec=`, `sqlspec_config=`, and `heartbeat_pool_config=` use non-replica, non-tenant primary pools (`validate_queue_sqlspec_config`).
3. **Wire plugins & routes**: Register `ChannelsPlugin(..., arbitrary_channels_allowed=True)` before `QueuePlugin`; configure `WorkerConfig` (`placement`, `terminal_retention`, `cancel_on_claim_loss`) and guard Cloud Tasks / HTTP maintenance routes (`mount_route=False` or `verify_oidc=True` / `trust_platform_auth=True`).
4. **Define & enqueue tasks**: Decorate with `@task`, load `task_modules` (or `discover_tasks()`), and inject `NamedDependency[QueueService]` in handlers.
5. **Operate**: Run `litestar queues run` / `run-consumer` for workers, `run-task` for one-shot jobs, and `run-maintenance --json` (or OIDC-guarded `build_maintenance_route`) on a bounded schedule.

</workflow>

<guardrails>

## Guardrails

- **Import backend and integration configs from submodules** — `.sqlspec`, `.advanced_alchemy` (`SQLAlchemyBackendConfig`), `.redis`, `.valkey`, and `litestar_queues.integrations.dishka`.
- **Use current symbol names** — `CloudRunExecutionConfig`, `TaskStatus`, `RetryBackoff`, `ScheduleConfig`, `QueueEventsConfig`, and `queue_table_name` (never removed legacy names).
- **Register `ChannelsPlugin` before `QueuePlugin`** with `arbitrary_channels_allowed=True` when live event streaming is enabled; never pass an unwrapped `MemoryChannelsBackend` to `QueueEventsConfig(channels=...)` under `placement="server"`.
- **Keep attempt-injected dependency parameters out of `enqueue()`** — parameters declared by `dependency_parameter_names(task)` (such as `FromDishka[...]`) raise `TypeError` when passed explicitly.
- **Keep SQLSpec queue pools unscoped** — never pass `is_replica=True` or `tenant_strategy` configs to `sqlspec=`, `sqlspec_config=`, or `heartbeat_pool_config=`.
- **Protect Cloud Tasks and HTTP maintenance routes** — set `mount_route=False` on producers, or `verify_oidc=True` (with `oidc_audience` for maintenance), `trust_platform_auth=True`, or `guards`; remember `opt=` merges over the default CSRF/auth exclusions.
- **Separate wakeups from events and retention** — leave `stale_after`, `terminal_retention`, and `event_retention_rules` as `None`/empty until an explicit policy exists; never drop `queue_task_reservation` (`queue_maintenance` is skipped only when PostgreSQL `maintenance_coordination="advisory_lock"` is selected).
- **Configure `heartbeat_pool_config` before enabling `threaded_heartbeat=True` on async SQLSpec adapters** — Redis, Valkey, and SQLAlchemy backends do not support threaded heartbeating.
- **Keep external dispatch outside open DB transactions** — use short DB lookup/commit scopes around Cloud Tasks / Cloud Run API calls.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] `litestar-queues>=0.17.0` and `litestar>=2.25.0` installed; `QueuePlugin` receives one `QueueConfig` with `WorkerConfig` under `QueueConfig.worker`
- [ ] Primary non-replica, non-tenant SQLSpec configs wired (plus `heartbeat_pool_config` when using `threaded_heartbeat=True` on async adapters); `ChannelsPlugin(..., arbitrary_channels_allowed=True)` registered before `QueuePlugin` when streaming
- [ ] `task_modules` or `discover_tasks()` loaded before string enqueueing or schedule sync; handlers inject `NamedDependency[QueueService]` (or `QueueServiceProvider` with Dishka) and annotate path/query params with `FromPath`/`FromQuery`
- [ ] Cloud Tasks / HTTP maintenance routes use `mount_route=False` on producers or OIDC/platform auth/guards on consumers; any overflow or deferred Cloud Run scheduler references registered execution backends
- [ ] Uniqueness uses one identity (`key` or `unique_by`), `max_argument_identity_bytes` bounds inputs, sensitive kwargs use `TaskPayloadProtector`, and maintenance runs on a bounded schedule

</validation>

<example>

## Example

**Task:** Persist report jobs with SQLSpec, deduplicate by arguments, expose paginated task listings, and enable OIDC-protected HTTP maintenance.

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
    """Enqueue a deduplicated report rendering task."""
    result = await queue_service.enqueue(render_report, report_id)
    return {"task_id": str(result.id), "status": result.status or "queued"}


@get("/reports/jobs")
async def list_report_jobs(
    queue_service: NamedDependency[QueueService], offset: FromQuery[int] = 0
) -> dict[str, object]:
    """Return paginated report tasks with has_more cursor hint."""
    page = await queue_service.list_tasks(queue="reports", limit=25, offset=offset)
    return {"total": page.total, "has_more": page.has_more, "count": len(page.items)}


sqlspec_config = AiosqliteConfig(connection_config={"database": "queue.db"})
queue_config = QueueConfig(
    queue_backend=SQLSpecBackendConfig(sqlspec_config=sqlspec_config, terminal_ttl=30 * 24 * 60 * 60),
    execution_backend="local",
    worker=WorkerConfig(placement="external", max_concurrency=4, queues=("reports",), cancel_on_claim_loss=True),
    maintenance=QueueMaintenanceConfig(
        time_budget=300,
        coordination_timeout=360,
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

</example>

## References Index

- **[Backends, Worker Configuration, Events, and Maintenance](references/backends-and-events.md)** — `task_dependency_provider`, `DishkaTaskDependencyProvider` (`bind_app_state`), `QueueServiceProvider`, `TaskPayloadProtector`, `on_final_failure`, `resident_only`, `threaded_heartbeat`, SQLSpec `maintenance_coordination="advisory_lock"`, Advanced Alchemy/Redis/Valkey setup, `ChannelsPlugin` ownership, and `QueueMaintenanceConfig` (`opt=`).
- **[Execution Backends](references/execution-backends.md)** — local, immediate, Cloud Run (`deferred_scheduler="cloudtasks"`), Cloud Tasks (`opt=`, `overflow_execution_backend`, `overflow_profiles`, `204`/`503`, `mount_route=False`, `verify_oidc=True`), Kafka, Pub/Sub, RabbitMQ, SQS, and delivery fencing.
- **[Namespacing and Expiry](references/namespacing.md)** — `namespace=`, `expires_in`/`expires_at`, `EventStreamConfig`, and lazy AsyncAPI stream metadata (`ASYNCAPI_INSTALLED`).

## Official References

- <https://github.com/cofin/litestar-queues>
- <https://pypi.org/project/litestar-queues/>

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
