# Tasks, Workers, DI, and CLI

- [Defining and Enqueuing Tasks](#defining-and-enqueuing-tasks)
- [Retries, Backoff, Cancellation, and Failure Hooks](#retries-backoff-cancellation-and-failure-hooks)
- [Worker Configuration and Placement](#worker-configuration-and-placement)
- [Dependency Injection and Payload Protection](#dependency-injection-and-payload-protection)
- [CLI and Standalone Entrypoints](#cli-and-standalone-entrypoints)

## Defining and Enqueuing Tasks

```python
from datetime import timedelta
from uuid import UUID

from litestar_queues import QueueEventActor, QueueService, RetryBackoff, non_retryable, task


@task(
    name="reports.render",
    queue="reports",
    priority=10,
    retries=3,
    retry_backoff=RetryBackoff(initial_delay=2.0, multiplier=2.0, max_delay=60.0, jitter=0.2),
    timeout=120,
    expires_in=timedelta(minutes=30),
    unique_by="arguments",
    unique_until="terminal",
    decode_arguments=True,
    actor=QueueEventActor(type="service", id="reports-worker", name="Reports Worker"),
)
async def render_report(report_id: UUID, *, format: str = "pdf") -> str:
    """Render one report or stop retries on permanent errors."""
    if format not in {"pdf", "csv"}:
        non_retryable("Unsupported format")
    return f"{report_id}.{format}"


async def submit(queue_service: QueueService, report_id: UUID) -> str:
    """Enqueue with overrides and inspect typed TaskResult[T]."""
    handle = await queue_service.enqueue(render_report, report_id, timeout=600, metadata={"origin": "api"})
    await handle.wait(timeout=30)
    if handle.is_terminal:
        return handle.result_as(str)
    await handle.cancel(include_running=True)
    return handle.status or "cancelled"
```

- **Typed handles (`TaskResult[T]`)**: `Task.enqueue()` returns `TaskResult[T]` exposing `is_terminal`, `result_as(type_)`, `cancel(include_running=...)`, `wait(timeout=...)`, and `refresh()`.
- **Routing kwargs on `Task.enqueue()`**: Keyword arguments declared on the task signature route to the task payload; undeclared enqueue options (`priority`, `run_after`, `description`, `metadata`, `retry_backoff`, etc.) configure execution. Passing both `scheduled_at` and `run_after` (or both `expires_at` and `expires_in`) raises `ValueError`.
- **Overrides & batching**: `Task.using(...)` supports `actor`, `scheduled_at`, `expires_at`, `metadata`, `service`, `retry_backoff`, `on_final_failure`, and `on_stale_failure`. Use `await queue_service.enqueue_many(requests)` for bulk inserts and `await queue_service.get_task_by_key(key)` for key lookups.
- **Uniqueness precedence**: Explicit enqueue `key` > `@task(key=...)` > `unique_by="task"` > `unique_by="arguments"` > none. Do not combine `key` with `unique_by` or set `unique_until="forever"` without an identity. Release forever reservations via `await queue_service.reset_task_identity(key)`.
- **Argument coercion**: `decode_arguments=True` (`QueueConfig` or `@task`) converts stored JSON values into annotated types (`UUID`, `Enum`, `msgspec.Struct`) before execution and raises `NonRetryableError` on conversion failure.
- **Schedules**: Use `@task(cron=..., interval=..., timezone="UTC", jitter=...)` (`"UTC"` / `"Etc/UTC"` avoid system tzdata; other timezones require `tzdata`). Set `resident_only=True` (`@task` or `ScheduleConfig`) to keep recurring schedules on resident workers only; push consumers, `QueueMaintenanceService`, and `placement="external"` lifespans pass `include_resident_only=False`.
- **Discovery**: Pass a sequence to `QueueConfig(task_modules=(...))` (bare `str`/`bytes` rejected) or call `discover_tasks(...)`.

## Retries, Backoff, Cancellation, and Failure Hooks

- **Retry backoff precedence**: Per-call `enqueue(..., retry_backoff=...)` > `@task` / `Task.using()` > `QueueConfig(retry_backoff=...)`. Pass `retry_backoff=0` to opt out at any level. `RetryBackoff` supports `initial_delay`, `multiplier`, `max_delay`, and `jitter`.
- **Non-retryable & cancellation**: Use `non_retryable("...")` / `@task(non_retryable=(ValueError,))` to abort retries (`NonRetryableError`), and `job_cancelled("...")` / `JobCancelledError` for cooperative cancellation. Both `non_retryable()` and `job_cancelled()` return `NoReturn`.
- **Failure logging**: `QueueService` logs sanitized `error` and `error_type` fields and attaches `exc_info` (except for `NonRetryableError`) without changing the `task.failed` event payload shape.
- **Terminal callbacks**: `on_final_failure` (`FinalFailureHandler`) runs once on retry exhaustion or `non_retryable`; `on_stale_failure` (`StaleFailureHandler`) handles stale-attempt failure. Callback exceptions log as warnings without masking the task failure.
- **Error sanitization & priority**: `QueueConfig(error_sanitizer=...)` rewrites persisted error strings; `stale_requeue_priority` accepts `"preserve"`, an `int` ceiling, or `Callable[[int], int]`.

## Worker Configuration and Placement

When `worker=` is omitted, `QueueConfig` selects `"external"` for `"immediate"` or self-scheduling backends (`cloudtasks`, `cloudrun` with `schedules_on_enqueue=True`), `"asgi"` for `"memory"`, and `"server"` otherwise.

| Field | Default | Notes |
| --- | --- | --- |
| `placement` | derived | `"server"`, `"asgi"`, or `"external"` |
| `cancel_on_claim_loss` | `True` | Cancels local task coroutine when claim ownership is lost |
| `heartbeat_miss_threshold` | `2` | Consecutive missed touches before claim loss (async and threaded loops) |
| `threaded_heartbeat` | `False` | Daemon heartbeat thread; supported on memory, ephemeral, and SQLSpec (async SQLSpec needs `heartbeat_pool_config=`) |
| `expiry_check_interval` | `60.0` | Pending deadline sweep interval (`None` disables) |
| `terminal_retention` | `None` | Worker cleanup age (inherits backend `terminal_ttl`) |
| `terminal_check_interval` | `300.0` | Interval for terminal cleanup sweeps |
| `requeue_on_shutdown` | `False` | Returns in-flight work to `pending` up to `max_interruptions=3` |
| `run_app_lifespan` | `True` | Enters `app.lifespan()` for standalone workers and CLI commands |

- **Heartbeat safety**: Confirmed touches reset the miss counter; rows absent from both `touched_task_ids` and `missed_task_ids` (for example PostgreSQL `SKIP LOCKED` skips) preserve the counter and pending `beat()` detail. Teardown catches and logs `null_heartbeats` errors without masking the exit code or `CancelledError`.
- **Standalone lifespans**: Use `QueuePlugin.open_worker_service(app)` or `standalone_app_lifespan(app)` when custom runners need Litestar lifespan resources. Check `QueuePlugin.get_running_service()` and `QueueService.is_open`.
- **Plugin teardown**: `QueuePlugin` publishes running state only after `QueueService.open()` finishes, clears refs upfront on shutdown, cancels the worker task if `Worker.stop()` raises, and restores the prior default service only if it still matches.

## Dependency Injection and Payload Protection

- **Custom providers/resolvers**: Pass `task_dependency_resolver` or `task_dependency_provider` (mutually exclusive) on `QueueConfig`. Resolved mappings are filtered to the task signature unless it accepts `**kwargs`.
- **Composing providers (`TaskDependencyGroup`)**: Group multiple providers/resolvers with `TaskDependencyGroup([...])`. They open in declaration order (rolling back on error), merge mappings left-to-right so later entries override earlier ones, and close in reverse order.
- **Dishka (`litestar-queues[dishka]`)**:

```python
from dishka import FromDishka, Provider, Scope, make_async_container
from dishka.integrations.litestar import setup_dishka
from litestar import Litestar

from litestar_queues import QueueConfig, QueuePlugin, QueuedTaskRecord, TaskExecutionContext, task
from litestar_queues.integrations.dishka import (
    DishkaTaskDependencyProvider,
    QueueServiceProvider,
    get_current_app_container,
    get_current_task_container,
)


class Greeter:
    def format(self, name: str) -> str:
        return f"Hello, {name}"


@task("greetings.send")
async def send_greeting(name: str, *, greeter: FromDishka[Greeter]) -> str:
    _ = (get_current_task_container(), get_current_app_container())
    return greeter.format(name)


def build_app() -> Litestar:
    deps = DishkaTaskDependencyProvider(scope=Scope.REQUEST)
    plugin = QueuePlugin(QueueConfig(queue_backend="memory", task_dependency_provider=deps))
    services = Provider()
    services.provide(Greeter, scope=Scope.APP)
    container = make_async_container(services, QueueServiceProvider(plugin))
    app = Litestar(plugins=[plugin])
    setup_dishka(container, app)
    return app
```

- `QueuePlugin` auto-borrows `app.state["dishka_container"]` via `bind_app_state` and releases it via `unbind_app_state` after open services drain — no manual post-init `deps.bind(container)` call is needed with `setup_dishka`.
- Each attempt's child container receives `context={QueuedTaskRecord: record, TaskExecutionContext: context}`. Forward references (including inside `Annotated[...]`) resolve cleanly while `Literal[...]` strings are skipped.
- Standalone workers (`placement="server"` or `"external"`) pass `container_factory=` so the factory opens lazily per worker process and closes on shutdown.
- `QueueServiceProvider(plugin, scope=Scope.REQUEST)` exposes `QueueService` and `QueueEventProducer`.
- **Payload sealing (`TaskPayloadProtector`)**: Pass an object implementing `seal(task_name, kwargs)` and `unseal(task_name, kwargs)` (sync or async) to `QueueConfig(payload_protector=...)`. Kwargs are sealed before persistence (and before `forever` reservations) and unsealed on claim.

## CLI and Standalone Entrypoints

Public facade: `litestar_queues.cli` (`queues_group`, `register`, `list_command`, `run_command`, `run_consumer_command`, `run_task_command`, `run_maintenance_command`, `status_command`, `scheduler_health_command`).

```bash
LITESTAR_APP=app:app litestar queues run --queue default --max-concurrency 4 --drain-timeout 60
LITESTAR_APP=app:app litestar queues run-consumer --backend sqs --max-concurrency 4 --drain-timeout 60
LITESTAR_APP=app:app litestar queues list --status pending --json
LITESTAR_APP=app:app litestar queues status --json
LITESTAR_APP=app:app litestar queues run-maintenance --json
python -m litestar_queues.consumer --task-id <uuid> --config-factory app:build_queue_config --task-modules app.tasks
```

Use `python -m litestar_queues.consumer` for Click-free Cloud Run Job containers (`--task-id`, `--config-factory`, `--task-modules`). `litestar queues run-task` also falls back to a loaded Litestar app when no config factory is set.
