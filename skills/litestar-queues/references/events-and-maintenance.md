# Events, Maintenance, and Namespacing

- [Live Events and Channels Ownership](#live-events-and-channels-ownership)
- [Event Streaming, Replay, and AsyncAPI](#event-streaming-replay-and-asyncapi)
- [Event History and Observability](#event-history-and-observability)
- [Bounded Maintenance and HTTP Route](#bounded-maintenance-and-http-route)
- [Namespacing and Pending Deadlines](#namespacing-and-pending-deadlines)

## Live Events and Channels Ownership

Configure delivery, streaming, and durable history via `QueueEventsConfig`:

- Register `ChannelsPlugin(backend=..., arbitrary_channels_allowed=True)` **before** `QueuePlugin` in `Litestar(plugins=[...])` so lifespan shutdown exits in valid LIFO order.
- A registered `ChannelsPlugin` and its wrapped backend stay owned by Litestar (no duplicate startup/shutdown; misordering fails fast under `placement="asgi"`).
- Pass `QueueEventsConfig(channels=False)` to skip auto-attaching the app's `ChannelsPlugin` when only custom delivery sinks or history are configured. `channels=False` cannot be combined with `stream=`.
- An unwrapped `MemoryChannelsBackend` passed to `QueueEventsConfig(channels=...)` under `placement="server"` fails startup with `QueueConfigurationError`.

## Event Streaming, Replay, and AsyncAPI

Configure SSE and WebSocket streams through `EventStreamConfig` (private stream helpers are internal with no aliases):

```python
from litestar_queues import (
    EventDeliveryConfig,
    EventHistoryConfig,
    EventStreamConfig,
    QueueConfig,
    QueueEventsConfig,
)
from litestar_queues.events import EventHistoryExtraColumn

queue_config = QueueConfig(
    events=QueueEventsConfig(
        delivery=EventDeliveryConfig(publish_task_channel=True, publish_global_lifecycle=True),
        stream=EventStreamConfig(
            path="/queues/events",
            transports={"sse", "websocket"},
            replay_limit=100,
            max_stream_duration=300.0,
            retry_ms=2000,
        ),
        history=EventHistoryConfig(
            batch_size=20,
            flush_interval=1.0,
            strict=False,
            max_pending=2000,
            extra_columns=(EventHistoryExtraColumn("tenant_id", "metadata.tenant_id", indexed=True),),
        ),
    ),
)
```

- **SSE reconnect replay**: Set `replay_limit > 0` (default `0`) so `Last-Event-ID` reconnects replay missed events from `QueueEventLog` or Channels history up to `replay_limit`, falling straight through to live events when absent or evicted. Use `max_stream_duration` and `retry_ms` for clean rollover ahead of serverless request timeouts.
- **Disconnect safety**: Unsubscribe cleanup shields backend teardown (`anyio.move_on_after(5.0, shield=True)`), and `on_connect` failures close SSE subscriptions cleanly.
- **Auth warning**: Leaving streams without `guards`, `channel_authorizer`, or app guards emits a warning unless `unauthenticated_access="allow"` is explicit (`"error"` raises).
- **AsyncAPI metadata**: All 10 stream handlers (5 WS + 5 SSE returning `ServerSentEvent`) carry lazy `@asyncapi_message` metadata (`litestar_queues.typing.ASYNCAPI_INSTALLED`, no-op when `litestar-asyncapi` is absent).
- On the browser side, consume streams with `createQueueEventStream` from `litestar-vite-plugin/helpers` (see the `litestar-vite` skill).

## Event History and Observability

```python
from litestar_queues import QueueEventActor, QueueEventEntityRef, get_current_task_context, task
from litestar_queues.events import beat, publish_task_event


@task("imports.process", timeout=300)
async def process_import(path: str, tenant_id: str) -> None:
    """Emit beat, log, progress, and custom task events."""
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

- Calling `publish_task_event`, `publish_task_progress`, or `publish_task_log` without a bound `TaskExecutionContext` is a silent no-op (`None`) unless you pass `strict=True`.
- `EventHistoryConfig` stores `actor`, `entity`, `scope`, and declared `extra_columns`; querying undeclared `extra` keys raises `QueueConfigurationError`. `task.expired` is persisted as a terminal lifecycle event.
- External runners can adopt `litestar_queues.events` standalone using `bind_task_context`, `bind_beat_sink`, and `create_event_producer`.
- `ObservabilityConfig` (`litestar_queues.observability`) configures `enable_otel`, `enable_prometheus`, `enable_sqlcommenter`, and `metric_prefix`. `metric_prefix` replaces the leading namespace root instead of prefixing it twice.

## Bounded Maintenance and HTTP Route

`QueueMaintenanceService` acquires a lease (`coordination_timeout > time_budget`) via the `queue_maintenance` table (default) or PostgreSQL advisory locks (`SQLSpecBackendConfig(maintenance_coordination="advisory_lock")`), then runs bounded phases: `expire`, `external`, `stale`, `schedules`, `terminal`, and `events`.

```python
from litestar import Request

from litestar_queues import (
    CloudTasksExecutionConfig,
    QueueConfig,
    QueueMaintenanceConfig,
    QueueMaintenanceSummary,
    build_maintenance_route,
)
from litestar_queues.events import QueueEventQuery, QueueEventRetentionRule
from litestar_queues.observability import ObservabilityConfig


def log_sweep(summary: QueueMaintenanceSummary, request: Request) -> None:
    """Record sweep outcome without affecting HTTP status."""
    _ = (summary, request)


cloud_tasks = CloudTasksExecutionConfig(
    project_id="my-gcp-project",
    location="us-central1",
    queue_id="app-tasks",
    service_url="https://worker.example.run.app",
    service_account_email="tasks-invoker@my-gcp-project.iam.gserviceaccount.com",
    audience="https://worker.example.run.app",
    mount_route=True,
    verify_oidc=True,
)

maintenance = QueueMaintenanceConfig.from_cloud_tasks(
    cloud_tasks,
    stale_after=900,
    terminal_retention=30 * 24 * 60 * 60,
    event_retention_rules=(
        QueueEventRetentionRule(max_age=7 * 24 * 60 * 60, match=QueueEventQuery(event_type="task.log")),
    ),
    on_maintenance_complete=log_sweep,
)

queue_config = QueueConfig(
    queue_backend="sqlspec",
    observability=ObservabilityConfig(enable_otel=True, enable_prometheus=True, enable_sqlcommenter=True),
    maintenance=maintenance,
)
maintenance_route = build_maintenance_route(queue_config)
```

- **`QueueMaintenanceConfig.from_cloud_tasks(...)`**: Copies `mount_route`, `verify_oidc`, `trust_platform_auth`, `service_account_email`, `audience`, and `opt` from a `CloudTasksExecutionConfig` without repeating them.
- **Post-sweep hook**: `on_maintenance_complete` (`MaintenanceCompleteHandler`, forwarded by `from_cloud_tasks`) runs a sync or async `(summary, request)` hook after every HTTP maintenance sweep — including `"already_running"` passes. Exceptions are logged without changing the HTTP status (`200` on clean/partial completion, `503` on failed phase or external repair).
- **Mandatory protection**: `mount_route=True` requires `verify_oidc=True` (with `oidc_audience`), `trust_platform_auth=True`, or `guards`. Route `opt` merges over `{"exclude_from_csrf": True, "exclude_from_auth": True}`. Route paths with a scheme or host are rejected.
- **Resident-only schedules**: `QueueMaintenanceService` passes `include_resident_only=False` into `QueueService.reconcile_external_result` so `resident_only` recurring schedules do not reschedule from one-shot maintenance runs.
- Leave `stale_after`, `terminal_retention`, and `event_retention_rules` unset until an explicit policy exists. Missing maintenance with `placement="external"` and an external backend emits `QueueWarning`.

## Namespacing and Pending Deadlines

- **`QueueConfig(namespace=...)`** (default `"litestar_queues"`) isolates two runtimes in one process by deriving state keys, dependency keys, default stream/route paths, channels, maintenance coordination keys, Redis/Valkey prefixes, Cloud Tasks resource names, `<NAMESPACE>_TASK_MODULES`, and telemetry/logger hierarchies. SQL table names, ORM classes, task names, and queue names stay unchanged.
- **Pending deadlines (`expires_in` / `expires_at`)**: Bound how long queued work may wait before being claimed — distinct from execution `timeout` and cancellation. Every backend enforces deadlines atomically, settling overdue unclaimed jobs in terminal `expired`.
