---
name: litestar-saq
description: "Use when working with litestar_saq, SAQPlugin, SAQConfig, QueueConfig, TaskQueues, CronJob, litestar workers run, background jobs, schedules, or SAQ UI. Not for litestar-queues, Celery, RQ, or Dramatiq."
---

# litestar-saq

`litestar-saq` 0.9.1 integrates [SAQ (Simple Async Queue)](https://github.com/tobymao/saq) with Litestar via `SAQPlugin`, `SAQConfig` / `QueueConfig`, `TaskQueues` DI, `CronJob` scheduling, `litestar workers run`, and an optional admin UI (`web_enabled=True`). Requires Python 3.11+, Litestar >=2.25.0, and SAQ >=0.26.5.

## Code Style Rules

- First positional arg of every task is `ctx: Context` (from `saq.types`, not `litestar_saq.typing.Context` which is OpenTelemetry context) or `ctx: dict[str, Any]`.
- Pass job payload as keyword arguments so task signatures and `queue.enqueue(...)` calls stay explicit.
- Inject `TaskQueues` via `NamedDependency[TaskQueues]` (registered under `SAQConfig.queues_dependency_key`, default `"task_queues"`).
- Bind validated request bodies with `JSONBody[Struct]` in controllers.

## Quick Reference

```bash
pip install litestar-saq
pip install "litestar-saq[redis]"     # Redis broker (add [hiredis] for C parser)
pip install "litestar-saq[psycopg]"   # PostgreSQL broker
pip install "litestar-saq[http]"      # HTTP broker
pip install "litestar-saq[otel]"      # OpenTelemetry spans
```

### Plugin & Broker Setup

Each `QueueConfig` accepts exactly one connection source: a `redis://` (`rediss://`, `redis+unix://`), `postgresql://` (or `postgres://`), or `http://` (or `https://`) `dsn`, or a `broker_instance` (supplying both or neither raises `ImproperlyConfiguredException`). Un-normalized SQLAlchemy PostgreSQL URLs (`postgresql+psycopg://`, `postgresql+asyncpg://`) must have the `+driver` suffix stripped.

```python
from litestar_saq import CronJob, QueueConfig, SAQConfig, SAQPlugin

from app.lib.settings import get_settings


def create_saq_plugin() -> SAQPlugin:
    settings = get_settings()
    return SAQPlugin(
        config=SAQConfig(
            use_server_lifespan=True,
            web_enabled=settings.saq.web_enabled,
            web_guards=settings.saq.web_guards,
            enable_otel=settings.saq.otel_enabled,
            queue_configs=[
                QueueConfig(
                    name="default",
                    dsn=settings.redis.url,
                    tasks=["app.domain.system.tasks.send_email"],
                    scheduled_tasks=[
                        CronJob(
                            function="app.domain.system.tasks.cleanup_sessions",
                            cron="*/15 * * * *",
                            timeout=120,
                        ),
                    ],
                ),
            ],
        ),
    )
```

- **Task registration names**: `tasks=["app.domain.system.tasks.send_email"]` imports the callable and registers it in `Worker.functions` under `fn.__qualname__` (`"send_email"` for module-level functions) — enqueue with `"send_email"`, not the dotted path. Passing `("custom", fn)` or `("custom", "mod.fn")` preserves the alias tuple as of `0.9.0` and registers `"custom"` on `Worker.functions`.
- **PostgreSQL (`litestar-saq[psycopg]`)**: Pass `PostgresQueueOptions(jobs_table=..., stats_table=..., versions_table=...)` (SAQ `>=0.24` names) and `broker_instance_options` for `psycopg_pool`. `manage_pool_lifecycle=True` defaults only when `dsn` is provided (not for caller-supplied `broker_instance`), and caller `broker_options` is not mutated. PostgreSQL job writes use SAQ's own pool (not atomic with app ORM sessions). See [Advanced Patterns](references/patterns.md#postgres-and-redis-backend-options).
- **HTTP (`litestar-saq[http]`)**: Configure `http://` or `https://` DSNs with `HttpQueueOptions` (`session_callback`, `swept_error_message`, `max_retries`, `retry_delay`, `retry_backoff`, `retry_jitter`). `QueueConfig.build_queue()` returns `HttpQueue` directly without double-wrapping.
- **OpenTelemetry**: As of `0.9.0`, `SAQPlugin.on_app_init()` passes `plugins=app_config.plugins` to `SAQConfig.should_enable_otel()`, so `enable_otel=None` (default) auto-detects `OpenTelemetryPlugin` in `app_config.plugins`. Set `enable_otel=True` explicitly when `litestar-saq[otel]` is installed without `OpenTelemetryPlugin` or when calling `SAQPlugin.get_workers()` directly.
- **Lifecycle hooks**: `startup`, `shutdown`, `before_process`, and `after_process` accept a callable, a bare dotted-path string, or a collection of either (`HookInput`). Bare dotted-path strings are supported as of `0.9.0` (no longer iterated character-by-character).

### Tasks, Heartbeats, and Enqueueing

```python
from litestar_saq import monitored_job
from saq.types import Context


@monitored_job()
async def rebuild_index(ctx: Context, *, index_name: str) -> dict[str, str]:
    """Rebuild an index while HeartbeatManager flushes touches."""
    await ctx["search"].rebuild(index_name)
    return {"status": "complete"}
```

- For long-running tasks, set `heartbeat >= 60` (greater than `HeartbeatManager`'s `30.0`s flush interval) alongside `@monitored_job()`. `heartbeat` is a stale-detection threshold, not an update interval. `QueueConfig` exposes `enable_heartbeat_manager` (default `True`) and `heartbeat_flush_interval` (default `30.0`), and `HeartbeatManager` starts and stops cleanly via `astop()` in both lifespan and separate-process workers.
- Enqueue via `queue = task_queues.get("default")` and `job = await queue.enqueue("send_email", ..., timeout=30, key=...)`. Handle `job is None` (duplicate `key` already exists) and explicitly `commit()` or `rollback()` any surrounding app DB session so workers never dequeue before `before_send` autocommit runs.

### CLI & Web UI

```bash
litestar --app app:app workers run
litestar --app app:app workers run --workers 4
litestar --app app:app workers run --queues emails --queues reports
litestar --app app:app workers status
```

There is no `--process` flag in `litestar-saq` 0.9.1. Setting `web_enabled=True` mounts the SAQ dashboard and JSON API at `web_path` (`"/saq"`); guard it in production with `web_guards=[...]`. `queue_detail` supports `offset` and `limit` query pagination (`FromQuery[int]`), and `job_detail` serializes jobs via `saq.web.common.job_dict`. When `queues_dependency_key` is customized alongside `web_enabled=True`, `0.9.1` scopes `task_queues` to `SAQController` via a `Router` so Litestar `>=2.25.0` starts without colliding with an app-level `task_queues` dependency. `workers run --queues` raises `ImproperConfigurationError` if no configured queues match.

### Job & Worker Options

| Option | Default | Use |
| --- | --- | --- |
| `timeout` | `10` | **Always set explicitly** (`0` disables) |
| `retries` / `retry_delay` / `retry_backoff` | `1` / `0.0` / `False` | Retry budget and backoff (`True` or max seconds) |
| `ttl` | `600` | Seconds to retain terminal job result (`0` forever, `-1` disabled) |
| `key` | generated | Stable uniqueness key (`enqueue()` returns `None` while occupied) |
| `heartbeat` | `0` | Seconds of silence before active job is considered stuck (`0` disables) |
| `scheduled` | `0` | Unix epoch seconds to delay execution |
| `priority` / `group_key` | `0` / `None` | PostgreSQL dequeue priority and per-group concurrency serialization |
| `timers` / `burst` | `None` / `False` | `PartialTimersDict` overrides and drain-then-exit burst mode (`dequeue_timeout > 0`) |
| `enable_heartbeat_manager` / `heartbeat_flush_interval` | `True` / `30.0` | Toggle batched `HeartbeatManager` and configure flush interval in seconds |

<workflow>

## Workflow

1. **Install**: Run `pip install litestar-saq` (plus `[redis]`, `[hiredis]`, `[psycopg]`, `[http]`, or `[otel]` as needed).
2. **Configure Queues**: Define `QueueConfig` entries with `dsn` (for portable multi-process `spawn`/`forkserver` workers) or `broker_instance`, plus `tasks` and `CronJob` entries with explicit `timeout`.
3. **Wire Plugin**: Pass `SAQConfig(queue_configs=[...], use_server_lifespan=..., web_enabled=..., web_guards=[...], enable_otel=...)` to `SAQPlugin` (`enable_otel=None` auto-detects `OpenTelemetryPlugin` during `on_app_init`).
4. **Author & Enqueue Tasks**: Accept `ctx: Context` first and keyword payload arguments; pull shared clients from `ctx` populated by `startup` hooks. Enqueue by `fn.__qualname__` or explicit `("alias", fn)` tuple name, inject `NamedDependency[TaskQueues]` in handlers, handle `None` on deduplicated `key=` enqueues, and commit app DB transactions immediately after enqueueing.
5. **Run Workers**: Use `use_server_lifespan=True` for local dev or run `litestar --app app:app workers run --workers N` as a separate service in production.

</workflow>

<guardrails>

## Guardrails

- **Always set `timeout`** on tasks and `CronJob`s (`10`s default is too short for most jobs).
- **Use `fn.__qualname__` or explicit alias tuple when enqueueing**: `tasks=["mod.fn"]` registers `"fn"` on `Worker.functions`; `("custom", fn)` and `("custom", "mod.fn")` tuples are preserved in `0.9.0+` and register `"custom"`.
- **Pair `heartbeat >= 60` with `@monitored_job()`** for long jobs (`HeartbeatManager` flushes every `30.0`s; pass `enable_heartbeat_manager` / `heartbeat_flush_interval` on `QueueConfig`).
- **Lifecycle hooks accept strings, callables, or lists**: bare dotted-path strings work in `0.9.0+` (wrap in a list if supporting `<=0.8.0`).
- **Strip SQLAlchemy driver suffixes and use `saq>=0.24` table options**: `postgresql://` and `postgres://` both work in `0.9.0+` (strip `+psycopg`/`+asyncpg`), and use `jobs_table`, `stats_table`, `versions_table` in `PostgresQueueOptions`. `manage_pool_lifecycle=True` defaults only when `dsn` is provided.
- **Commit DB rows before/on `enqueue()`**: SAQ uses a separate pool and can dequeue before `before_send` commits; roll back if duplicate `key=` returns `None`.
- **Use `dsn` for multi-process workers**: `prepare_config_for_spawn()` rejects `broker_instance`-only queues. `run_saq_worker()` creates and closes its own event loop (`asyncio.new_event_loop()`).
- **Protect the SAQ UI and check OpenTelemetry detection**: configure `web_guards=[...]` when `web_enabled=True` (custom `queues_dependency_key` is scoped to `SAQController` in `0.9.1+`). `enable_otel=None` auto-detects `OpenTelemetryPlugin` in `on_app_init()`; pass `enable_otel=True` explicitly when `OpenTelemetryPlugin` is absent or when calling `get_workers()` directly.
- **Use graceful shutdown controls and `InitPlugin`**: configure `shutdown_grace_period_s` and `cancellation_hard_deadline_s` on long-running queues. `SAQPlugin` subclasses `InitPlugin` (not deprecated `InitPluginProtocol`).

</guardrails>

<validation>

## Validation Checkpoint

- [ ] `SAQPlugin` registered in `app.plugins` with explicit `use_server_lifespan`, `web_guards` (when `web_enabled=True`), and `enable_otel` (`None` auto-detects `OpenTelemetryPlugin` in `on_app_init`)
- [ ] Each `QueueConfig` sets one of `dsn` (`postgresql://`, `postgres://`, `redis://`, `http://`, `https://`) or `broker_instance` (using `dsn` for multi-process workers)
- [ ] Lifecycle hooks passed as callable, dotted-path string, or list; `PostgresQueueOptions` uses `jobs_table`, `stats_table`, `versions_table`
- [ ] Tasks accept `ctx: Context` first + keyword payloads, set explicit `timeout` (and `heartbeat >= 60` + `@monitored_job()` for long work)
- [ ] Handlers use `JSONBody[Struct]` + `NamedDependency[TaskQueues]`, enqueue by `fn.__qualname__` (or explicit tuple alias), handle `None` on `key=` dedup, and commit DB sessions

</validation>

<example>

## Example

**Task:** Wire `SAQPlugin` with startup hooks, `CronJob`, `JSONBody` DTO, and `TaskQueues` controller enqueueing.

```python
import msgspec
from litestar import Controller, Litestar, post
from litestar.di import NamedDependency
from litestar.params import JSONBody
from litestar_saq import CronJob, QueueConfig, SAQConfig, SAQPlugin, TaskQueues
from saq.types import Context


class NotificationCreate(msgspec.Struct):
    """Payload for scheduling an outbound email job."""

    email: str
    subject: str
    body: str


async def worker_startup(ctx: Context) -> None:
    """Initialize shared resources for this worker."""
    ctx["mailer"] = object()


async def send_email(ctx: Context, *, recipient: str, subject: str, body: str) -> None:
    """Send an email as a background job."""
    _ = (ctx["mailer"], recipient, subject, body)


async def cleanup_sessions(ctx: Context) -> None:
    """Purge expired sessions every 15 minutes."""
    _ = ctx


class NotificationController(Controller):
    path = "/api/notifications"

    @post("/")
    async def queue_notification(
        self,
        data: JSONBody[NotificationCreate],
        task_queues: NamedDependency[TaskQueues],
    ) -> dict[str, str]:
        """Enqueue an email notification deduplicated by recipient address."""
        queue = task_queues.get("default")
        job = await queue.enqueue(
            "send_email",
            recipient=data.email,
            subject=data.subject,
            body=data.body,
            timeout=30,
            retries=2,
            key=f"notify-{data.email}",
        )
        return {"status": "queued" if job is not None else "duplicate"}


saq_plugin = SAQPlugin(
    config=SAQConfig(
        use_server_lifespan=True,
        queue_configs=[
            QueueConfig(
                name="default",
                dsn="redis://localhost:6379/0",
                startup=["app.domain.system.tasks.worker_startup"],
                tasks=["app.domain.system.tasks.send_email", "app.domain.system.tasks.cleanup_sessions"],
                scheduled_tasks=[
                    CronJob(function="app.domain.system.tasks.cleanup_sessions", cron="*/15 * * * *", timeout=120)
                ],
            ),
        ],
    ),
)

app = Litestar(route_handlers=[NotificationController], plugins=[saq_plugin])
```

</example>

## References Index

- **[Advanced Patterns](references/patterns.md)** — Heartbeat tuning, dead-letter handling, job chaining, queue priorities, worker lifecycle hooks, timers, burst mode, and Postgres/Redis/HTTP options.
- **[Sidecar Worker Pattern](references/postgres-native-sidecar-worker.md)** — Optional application-owned sidecar architecture (`litestar-queues` is the first-party default for SQLSpec queues).
- **[Litestar WebSockets & Channels](../litestar/references/websockets.md)** — Publish from a SAQ task to Litestar Channels for real-time UI updates.

## Official References

- <https://litestar-org.github.io/litestar-saq/>
- <https://github.com/litestar-org/litestar-saq>
- <https://pypi.org/project/litestar-saq/>
- <https://github.com/tobymao/saq>

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
