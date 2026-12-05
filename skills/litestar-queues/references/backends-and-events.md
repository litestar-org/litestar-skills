# Backends, Worker Configuration, Events, and Maintenance

## Dependency Injection and Error Sanitization

Supply attempt-scoped dependencies to task handlers through `task_dependency_resolver` or `task_dependency_provider`:

```python
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

from litestar_queues import QueueConfig, QueuedTaskRecord, Task, TaskExecutionContext


@asynccontextmanager
async def provide_task_dependencies(
    task: Task[Any, Any],
    record: QueuedTaskRecord,
    context: TaskExecutionContext,
) -> AsyncIterator[Mapping[str, Any]]:
    _ = (task, context)
    yield {"attempt_id": str(record.id)}


def sanitize_task_error(exc: BaseException, record: QueuedTaskRecord) -> str:
    _ = (exc, record)
    return "An internal error occurred during task processing"


queue_config = QueueConfig(
    queue_backend="sqlspec",
    task_dependency_provider=provide_task_dependencies,
    error_sanitizer=sanitize_task_error,
    stale_requeue_priority="preserve",
)
```

`task_dependency_provider` enters an async context manager for each attempt, merges the yielded mapping into task keyword arguments, and guarantees clean exit on success, error, timeout, or cancellation.

When the application uses **Dishka**, task handlers can either receive dependencies from `task_dependency_provider` or resolve an async `Scope.REQUEST` container that reuses an active in-process request container (`request_container_var.get()`) when running inline and opens a fresh worker scope when running in an external worker:

```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from dishka import AsyncContainer, Scope

from app.config.ioc import get_worker_container, request_container_var


@asynccontextmanager
async def resolve_task_container() -> AsyncIterator[AsyncContainer]:
    active = request_container_var.get()
    if active is not None:
        yield active
        return
    container = get_worker_container()
    async with container(scope=Scope.REQUEST) as request_container:
        token = request_container_var.set(request_container)
        try:
            yield request_container
        finally:
            request_container_var.reset(token)
```

`error_sanitizer` converts a raw exception into the task's persisted error string. `stale_requeue_priority` controls priority on stale task recovery (`"preserve"`, an `int`, or a `Callable[[int], int]`).

## Worker Configuration, Standalone Lifespans, and Role-Aware Factory

`WorkerConfig` exposes durability and lifecycle controls for both in-process and standalone workers:

- `cancel_on_claim_loss=True`: cancels the local task coroutine when heartbeat ownership is lost so duplicate execution windows close immediately.
- `expiry_check_interval=60.0`: interval between pending-job deadline sweeps (`None` disables).
- `terminal_retention=None` / `terminal_check_interval=300.0`: worker-side terminal record cleanup age (inherits `SQLSpecBackendConfig.terminal_ttl` when `None`).
- `run_app_lifespan=True`: controls whether `QueuePlugin.open_worker_service(app)` and `QueuePlugin.standalone_app_lifespan(app)` enter `app.lifespan()` for standalone workers, consumers, and maintenance runners.

When mounting live task events with `QueueEventsConfig`, register `ChannelsPlugin(backend=..., arbitrary_channels_allowed=True)` **before** `QueuePlugin` in `Litestar(plugins=[...])` so lifespan shutdown exits in valid LIFO order.

```python
from typing import Any, Literal

from litestar import Litestar
from litestar.channels import ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend

from litestar_queues import (
    CloudTasksExecutionConfig,
    EventDeliveryConfig,
    EventHistoryConfig,
    EventStreamConfig,
    QueueConfig,
    QueueEventsConfig,
    QueueMaintenanceConfig,
    QueuePlugin,
    WorkerConfig,
)
from litestar_queues.backends.sqlspec import SQLSpecBackendConfig, SQLSpecWorkerWakeupConfig

RuntimeRole = Literal["web", "worker", "cli"]


def create_queue_config(
    *,
    sqlspec_config: Any,
    target: Literal["local", "cloudtasks"] = "local",
    role: RuntimeRole = "web",
) -> QueueConfig:
    is_worker = role == "worker"
    use_cloud_tasks = target == "cloudtasks"
    execution_backend: Literal["local"] | CloudTasksExecutionConfig = (
        CloudTasksExecutionConfig(
            project_id="my-gcp-project",
            location="us-central1",
            queue_id="app-tasks",
            service_url="https://worker.example.run.app",
            service_account_email="tasks-invoker@my-gcp-project.iam.gserviceaccount.com",
            mount_route=is_worker,
            verify_oidc=is_worker,
        )
        if use_cloud_tasks
        else "local"
    )
    return QueueConfig(
        queue_backend=SQLSpecBackendConfig(
            sqlspec_config=sqlspec_config,
            queue_table_name="queue_task",
            event_history_table_name="queue_task_event_history",
            worker_wakeups=None if use_cloud_tasks else SQLSpecWorkerWakeupConfig(queue_table_name="event_queue"),
            manage_schema=False,
            terminal_ttl=30 * 24 * 60 * 60,
        ),
        execution_backend=execution_backend,
        worker=WorkerConfig(
            placement="asgi" if (target == "local" and role == "web") else "external",
            batch_size=10,
            max_concurrency=8,
            queue_concurrency={"high_priority": 4, "default": 4},
            queues=("high_priority", "default"),
            poll_interval=0.25,
            heartbeat_interval=30,
            heartbeat_miss_threshold=2,
            cancel_on_claim_loss=True,
            graceful_shutdown_timeout=60,
            requeue_on_shutdown=False,
        ),
        maintenance=QueueMaintenanceConfig(
            time_budget=300,
            coordination_timeout=360,
            stale_after=900,
            terminal_retention=30 * 24 * 60 * 60,
            mount_route=is_worker,
            verify_oidc=is_worker,
            oidc_audience="https://worker.example.run.app/_litestar-queues/maintenance" if is_worker else None,
            oidc_service_account_email=("scheduler@my-gcp-project.iam.gserviceaccount.com" if is_worker else None),
        ),
        events=QueueEventsConfig(
            delivery=EventDeliveryConfig(publish_task_channel=True, publish_global_lifecycle=True),
            stream=EventStreamConfig(path="/queues/events", transports={"sse", "websocket"}) if role == "web" else None,
            history=EventHistoryConfig(batch_size=1),
        ),
    )


def build_web_app(sqlspec_config: Any) -> Litestar:
    channels = ChannelsPlugin(backend=MemoryChannelsBackend(), arbitrary_channels_allowed=True)
    queue_plugin = QueuePlugin(create_queue_config(sqlspec_config=sqlspec_config, role="web"))
    return Litestar(plugins=[channels, queue_plugin])
```

Use `async with queue_plugin.open_worker_service(app) as service:` (or `standalone_app_lifespan`) when running custom worker loops or maintenance scripts that depend on Litestar lifespan resources.

## SQLSpec Backend

Choose between **package-managed** (`manage_schema=True`, default) and **application-managed** (`manage_schema=False`) SQLSpec schema strategies:

```python
from sqlspec.adapters.asyncpg import AsyncpgConfig

from litestar_queues import QueueConfig
from litestar_queues.backends.sqlspec import SQLSpecBackendConfig, SQLSpecWorkerWakeupConfig
from litestar_queues.backends.sqlspec.extension import configure_queue_migration_extension

package_managed_config = QueueConfig(
    queue_backend=SQLSpecBackendConfig(
        sqlspec_config=AsyncpgConfig(
            connection_config={"dsn": "postgresql://postgres:postgres@127.0.0.1:5432/app"},
            extension_config={"events": {"queue_table": "event_queue"}},
        ),
        queue_table_name="queue_task",
        event_history_table_name="queue_task_event_history",
        worker_wakeups=SQLSpecWorkerWakeupConfig(queue_table_name="event_queue"),
        manage_schema=True,
        terminal_ttl=30 * 24 * 60 * 60,
    ),
    execution_backend="local",
)

standalone_sqlspec_config = AsyncpgConfig(
    connection_config={"dsn": "postgresql://postgres:postgres@127.0.0.1:5432/app"},
    migration_config={"script_location": "migrations"},
)
configure_queue_migration_extension(
    standalone_sqlspec_config,
    queue_table_name="queue_task",
    event_history_enabled=True,
    event_history_table_name="queue_task_event_history",
)
```

- When `manage_schema=True`, `QueuePlugin` registers `"litestar_queues"` (`0001_create_queue_tasks`) and `"events"` extension migrations using `migration_mode="reconcile"` by default (pass `migration_mode="versioned"` for explicit versioned tracking; requires `sqlspec>=0.72.2`).
- `validate_queue_sqlspec_config` (`litestar_queues.backends.sqlspec.config` / `.schema`) runs against `sqlspec=`, `sqlspec_config=`, and `heartbeat_pool_config=`, rejecting read-replica configs (`is_replica=True`) and `driver_features["tenant_strategy"]`.
- `SQLSpecBackendConfig.terminal_ttl` sets filtered row-level expiration on CockroachDB and Cloud Spanner schemas and propagates as default retention to `WorkerConfig`.
- `SQLSpecBackendConfig.worker_wakeups` defaults to `SQLSpecWorkerWakeupConfig` (`notify_queue` on PostgreSQL, `poll_queue` on DuckDB); set `worker_wakeups=None` for Cloud Tasks.
- `await queue_service.list_tasks(...)` returns `TaskListPage` (`items`, `limit`, `offset`, `total`, and `has_more`).

## Advanced Alchemy, Redis, and Valkey Backends

```python
from advanced_alchemy.extensions.litestar import SQLAlchemyAsyncConfig

from litestar_queues import QueueConfig
from litestar_queues.backends.advanced_alchemy import SQLAlchemyBackendConfig
from litestar_queues.backends.redis import RedisBackendConfig

alchemy_queue = QueueConfig(
    queue_backend=SQLAlchemyBackendConfig(
        sqlalchemy_config=SQLAlchemyAsyncConfig(connection_string="sqlite+aiosqlite:///queue.db"),
        worker_wakeups=False,
    ),
)

redis_queue = QueueConfig(
    queue_backend=RedisBackendConfig(url="redis://localhost:6379/0", key_prefix="litestar_queues", worker_wakeups=True),
)
```

Compose `QueueTaskModelMixin`, `QueueEventHistoryModelMixin`, `QueueMaintenanceModelMixin`, and `QueueTaskReservationModelMixin` (`litestar_queues.backends.advanced_alchemy`) for custom ORM models. Use `ValkeyBackendConfig` (`litestar_queues.backends.valkey`) for Valkey; call `await backend.rebuild_maintenance_indexes()` after key backfill.

## Events, Logging, Progress, and Event History Queries

```python
from typing import Any

from litestar_queues import QueueConfig, get_current_task_context, task
from litestar_queues.events import (
    EventDeliveryConfig,
    EventHistoryConfig,
    EventHistoryExtraColumn,
    EventStreamConfig,
    QueueEventActor,
    QueueEventEntityRef,
    QueueEventsConfig,
    beat,
    publish_task_event,
)

queue_config = QueueConfig(
    events=QueueEventsConfig(
        channels=channels_backend,
        delivery=EventDeliveryConfig(publish_task_channel=True, publish_global_lifecycle=True),
        stream=EventStreamConfig(path="/queues/events", transports={"sse", "websocket"}),
        history=EventHistoryConfig(
            batch_size=1,
            strict=True,
            max_pending=2000,
            extra_columns=(EventHistoryExtraColumn("tenant_id", "metadata.tenant_id", indexed=True),),
        ),
    ),
)


@task("imports.process", timeout=300)
async def process_import(path: str, tenant_id: str) -> None:
    """Emit beat, log, progress, and custom events for a running import."""
    beat("validating")
    context = get_current_task_context()
    entity = QueueEventEntityRef(type="import", id=path, name=path)
    actor = QueueEventActor(type="tenant", id=tenant_id)
    if context is not None:
        await context.log("Import started", level="info", entity=entity, payload={"stage": "validating"})
        await context.progress(current=50, total=100, message="Halfway", entity=entity, payload={"stage": "importing"})
        await publish_task_event(
            "custom.checkpoint",
            message="Checkpoint reached",
            scope_key=f"tenant:{tenant_id}",
            actor=actor,
            entity=entity,
        )
```

## Observability, Advisory-Locked Sweepers, and HTTP Maintenance

`QueueMaintenanceService` acquires a distributed coordination lease (`coordination_timeout > time_budget`) in `queue_maintenance` (advisory-locked / fenced so concurrent schedulers cannot overlap) and runs bounded batches across `expire`, `external`, `stale`, `schedules`, `terminal`, and `events`:

```python
from litestar_queues import QueueConfig, QueueMaintenanceConfig, build_maintenance_route
from litestar_queues.events import QueueEventQuery, QueueEventRetentionRule
from litestar_queues.observability import ObservabilityConfig

queue_config = QueueConfig(
    queue_backend="sqlspec",
    observability=ObservabilityConfig(enable_otel=True, enable_prometheus=True, enable_sqlcommenter=True),
    scheduler_canary_task="health.canary",
    maintenance=QueueMaintenanceConfig(
        time_budget=300,
        coordination_timeout=360,
        external_limit=100,
        stale_after=900,
        stale_limit=100,
        terminal_retention=30 * 24 * 60 * 60,
        terminal_limit=1000,
        event_retention_rules=(
            QueueEventRetentionRule(max_age=7 * 24 * 60 * 60, match=QueueEventQuery(event_type="task.log")),
        ),
        event_limit=1000,
        mount_route=True,
        verify_oidc=True,
        oidc_audience="https://worker.example.run.app/_litestar-queues/maintenance",
        oidc_service_account_email="scheduler@my-gcp-project.iam.gserviceaccount.com",
    ),
)
maintenance_handler = build_maintenance_route(queue_config)
```

When `mount_route=True`, `QueuePlugin` mounts `POST` at `route_path` (default `/_litestar-queues/maintenance`) returning `200` on clean/partial completion or `503` if any phase or external repair failed. Protection is mandatory (`verify_oidc=True` with `oidc_audience`, `trust_platform_auth=True`, or `guards`).
