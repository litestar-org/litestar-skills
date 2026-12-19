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

`task_dependency_provider` enters an async context manager for each attempt, merges the yielded mapping into task keyword arguments, and guarantees clean exit on success, error, timeout, or cancellation. Explicit positional and keyword arguments passed to `enqueue()` take precedence over provider and resolver keys, while `_task_context` remains authoritative over positional collisions. Providers may implement `dependency_parameter_names(task)` to exclude attempt-injected parameters from stored payloads and `unique_by="arguments"` identity; passing those declared parameters explicitly to `enqueue()` raises `TypeError`.

When the application uses **Dishka**, install `litestar-queues[dishka]` (`dishka>=1.10.1,<2`) and use the first-party integration in `litestar_queues.integrations.dishka`:

```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from dishka import FromDishka, Provider, Scope, make_async_container
from dishka.integrations.litestar import inject, setup_dishka
from litestar import Litestar, post
from litestar.params import FromPath

from litestar_queues import QueueConfig, QueuePlugin, QueueService, WorkerConfig, task
from litestar_queues.integrations.dishka import (
    DishkaTaskDependencyProvider,
    QueueServiceProvider,
    get_current_app_container,
    get_current_task_container,
)


class GreetingService:
    """Application service resolved per task attempt."""

    def format(self, name: str) -> str:
        return f"Hello, {name}"


@task("greetings.send")
async def send_greeting(name: str, *, service: FromDishka[GreetingService]) -> str:
    """Resolve FromDishka parameters in a fresh attempt scope."""
    _ = (get_current_task_container(), get_current_app_container())
    return service.format(name)


@post("/greet/{name:str}")
@inject
async def enqueue_greeting(name: FromPath[str], queue: FromDishka[QueueService]) -> dict[str, str]:
    """Enqueue a task using the Dishka-provided QueueService."""
    result = await queue.enqueue(send_greeting, name)
    return {"task_id": str(result.id)}


def build_dishka_app() -> Litestar:
    dependencies = DishkaTaskDependencyProvider(scope=Scope.REQUEST)
    queue_plugin = QueuePlugin(
        QueueConfig(
            queue_backend="memory",
            worker=WorkerConfig(placement="asgi"),
            task_dependency_provider=dependencies,
        )
    )
    services = Provider()
    services.provide(GreetingService, scope=Scope.APP)
    container = make_async_container(services, QueueServiceProvider(queue_plugin))

    @asynccontextmanager
    async def dishka_lifespan(_app: Litestar) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await container.close()

    app = Litestar(route_handlers=[enqueue_greeting], plugins=[queue_plugin], lifespan=[dishka_lifespan])
    setup_dishka(container, app)
    dependencies.bind(container)
    return app
```

- `DishkaTaskDependencyProvider(scope=Scope.REQUEST, container_factory=None)` opens a fresh child container per attempt, invalidates the active `ContextVar` containers during teardown, and reuses `dishka.integrations.base.default_parse_dependency`. `QueuePlugin` automatically borrows `app.state["dishka_container"]` via `bind_app_state(app.state)` on startup (when neither `bind()` nor `container_factory` is set) and releases it via `unbind_app_state()` on shutdown once open services drain — so apps using `setup_dishka(container, app)` do not need a manual post-init `dependencies.bind(container)` call.
- It resolves quoted inner forward references (such as `FromDishka["Service"]` and `FromDishka[list["Service"]]`) and class-callable `__init__` globals while skipping `Literal[...]` string arguments; unresolved references raise `QueueConfigurationError`.
- For standalone workers (`placement="server"` or `"external"`), pass `container_factory=make_container`: the factory runs lazily on the first task attempt in the worker process and closes on queue shutdown. A root supplied through `bind(container)` remains caller-owned.
- `QueueServiceProvider(queue_plugin, scope=Scope.REQUEST)` exposes `QueueService` and `QueueEventProducer` via `queue_plugin.get_running_service()` and raises `RuntimeError` outside the running lifecycle. Helpers can call `get_current_task_container()` and `get_current_app_container()` inside an attempt.
- The `litestar-autowire` `queues` integration discovers task modules while `QueuePlugin` owns `task_dependency_provider`.

`error_sanitizer` converts a raw exception into the task's persisted error string. `stale_requeue_priority` controls priority on stale task recovery (`"preserve"`, an `int`, or a `Callable[[int], int]`).

### Payload Protection, Final Failure Hooks, and Resident-Only Schedules

- **At-rest payload sealing (`TaskPayloadProtector`)**: Pass an object implementing runtime-checkable `TaskPayloadProtector` (`seal(task_name, kwargs)` and `unseal(task_name, kwargs)`, sync or async) to `QueueConfig(payload_protector=...)`. `QueueService.enqueue()` seals kwargs before persistence, and `claim_task()` / `claim_tasks()` unseal records (preserving unsealed kwargs through `Worker` assignment).
- **Terminal failure callback (`FinalFailureHandler`)**: Set `on_final_failure=handler` on `@task(...)` or `task.using(on_final_failure=...)` (`Callable[[QueuedTaskRecord, BaseException], object | Awaitable[object]]`). Runs once when a task fails permanently (non-retryable error or retries exhausted); sync handlers execute via the sync executor, and callback exceptions are logged as warnings without masking the task failure.
- **Resident-only schedules (`ScheduleConfig.resident_only`)**: Set `@task(..., resident_only=True)` (or `ScheduleConfig(..., resident_only=True)`) for schedules that must only execute in resident worker processes. Push consumers, `QueueMaintenanceService`, and `QueuePlugin` lifespan under `placement="external"` pass `include_resident_only=False` to `initialize_schedules`, `has_registered_schedules`, `reassert_schedules`, and `execute_record`.

## Worker Configuration, Standalone Lifespans, and Role-Aware Factory

`WorkerConfig` exposes durability and lifecycle controls for both in-process and standalone workers:

- `cancel_on_claim_loss=True`: cancels the local task coroutine when heartbeat ownership is lost so duplicate execution windows close immediately.
- `threaded_heartbeat=False`: moves heartbeat renewal onto a dedicated daemon thread via `BaseQueueBackend.open_threaded_heartbeater() -> ThreadedHeartbeater` so CPU-bound or blocked event loops do not lose claims. Supported by `InMemoryQueueBackend`, `EphemeralQueueBackend`, and `SQLSpecQueueBackend`; unsupported on `RedisQueueBackend`, `ValkeyQueueBackend`, and `SQLAlchemyBackend` (raises `QueueConfigurationError`). On async SQLSpec adapters, `SQLSpecBackendConfig.heartbeat_pool_config` is required so the heartbeat thread owns an isolated pool and event loop.
- `expiry_check_interval=60.0`: interval between pending-job deadline sweeps (`None` disables).
- `terminal_retention=None` / `terminal_check_interval=300.0`: worker-side terminal record cleanup age (inherits `SQLSpecBackendConfig.terminal_ttl` when `None`).
- `run_app_lifespan=True`: controls whether `QueuePlugin.open_worker_service(app)` and `QueuePlugin.standalone_app_lifespan(app)` enter `app.lifespan()` for standalone workers, consumers, and maintenance runners.

When mounting live task events with `QueueEventsConfig`, register `ChannelsPlugin(backend=..., arbitrary_channels_allowed=True)` **before** `QueuePlugin` in `Litestar(plugins=[...])` so lifespan shutdown exits in valid LIFO order:

- A registered `ChannelsPlugin` in `app.plugins` **and any backend instance wrapped by it** remain owned by Litestar (no duplicate startup/shutdown; misordered registration fails fast under `placement="asgi"`).
- A bare Channels backend (such as `MemoryChannelsBackend(history=100)`) or an unregistered `ChannelsPlugin` passed via `QueueEventsConfig(channels=...)` is started and stopped by `QueuePlugin`.
- An unwrapped `MemoryChannelsBackend` passed to `QueueEventsConfig(channels=...)` under `placement="server"` is rejected at startup with `QueueConfigurationError`.
- `QueuePlugin` publishes the running service and `observability_runtime` state only after `QueueService.open()` completes, clears plugin references upfront during teardown, cancels the worker task if `Worker.stop()` raises, closes `QueueService`, and clears the global default service only when it still matches the closing instance.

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

Use `async with queue_plugin.open_worker_service(app) as service:` (or `standalone_app_lifespan`) when running custom worker loops or maintenance scripts that depend on Litestar lifespan resources. Check `queue_plugin.get_running_service()` (or `service.is_open`) when integrating external DI providers against the active worker or application service.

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
- **Maintenance coordination (`maintenance_coordination`)**: `SQLSpecBackendConfig.maintenance_coordination` (`MaintenanceCoordinationMode = Literal["table", "advisory_lock"]`, default `"table"`) selects between table-backed lease rows (`queue_maintenance`) and PostgreSQL session advisory locks (`pg_try_advisory_lock` / `pg_advisory_unlock` via `advisory_lock_keys(namespace, name)` on `ADVISORY_LOCK_ADAPTERS = {"asyncpg", "psycopg", "psqlpy"}`). `"advisory_lock"` rejects non-PostgreSQL adapters with `QueueConfigurationError` and omits `queue_maintenance` DDL across `create_schema()`, `0001_create_queue_tasks`, and `reconcile` (also pass `maintenance_coordination="advisory_lock"` to `configure_queue_migration_extension(...)`).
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

Compose `QueueTaskModelMixin`, `QueueEventHistoryModelMixin`, `QueueMaintenanceModelMixin`, and `QueueTaskReservationModelMixin` (`litestar_queues.backends.advanced_alchemy`; requires `advanced-alchemy>=1.13.0b2` and `sqlalchemy>=2.0.41`) for custom ORM models. Use `ValkeyBackendConfig` (`litestar_queues.backends.valkey`) for Valkey; call `await backend.rebuild_maintenance_indexes()` after key backfill.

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

## Observability, Coordinated Sweepers, and HTTP Maintenance

`QueueMaintenanceService` acquires a distributed coordination lease (`coordination_timeout > time_budget`) via the `queue_maintenance` table (default `"table"` mode) or PostgreSQL session advisory locks (`SQLSpecBackendConfig(maintenance_coordination="advisory_lock")`) so concurrent schedulers do not overlap, then runs bounded batches across `expire`, `external`, `stale`, `schedules`, `terminal`, and `events`:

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

When `mount_route=True`, `QueuePlugin` mounts `POST` at `route_path` (default `/_litestar-queues/maintenance`) returning `200` on clean/partial completion or `503` if any phase or external repair failed. Protection is mandatory (`verify_oidc=True` with `oidc_audience`, `trust_platform_auth=True`, or `guards`). Pass `QueueMaintenanceConfig(opt={...})` to merge custom route metadata over the default `{"exclude_from_csrf": True, "exclude_from_auth": True}`.
