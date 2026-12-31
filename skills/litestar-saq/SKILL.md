---
name: litestar-saq
description: "Run SAQ background jobs, cron schedules, and the admin UI in Litestar. Use when configuring SAQPlugin, QueueConfig, TaskQueues, CronJob, or litestar workers run. Don't use for litestar-queues, Celery, RQ, or Dramatiq."
license: MIT
user-invocable: false
disable-slash-command: true
---

# litestar-saq

`litestar-saq` integrates SAQ with Litestar via `SAQPlugin` (`InitPlugin` + `CLIPlugin`), `SAQConfig` / `QueueConfig`, `TaskQueues` DI, `CronJob` schedules, `litestar workers run`, and an optional admin UI. Requires Python `>=3.11`, `litestar>=2.25.0`, and `saq>=0.26.5`.

## Rules

- Put `ctx: Context` (from `saq.types`, not `litestar_saq.typing.Context`) as the first positional parameter of every task, and pass job payloads as keyword arguments.
- Always set `timeout` explicitly on tasks and `CronJob`s; the `10`s default is too short for most jobs.
- Pass exactly one connection source per `QueueConfig`: `dsn` (`redis://`, `rediss://`, `redis+unix://`, `postgresql://`, `postgres://`, `http://`, `https://`) or `broker_instance`. Strip SQLAlchemy `+driver` suffixes (`+psycopg`, `+asyncpg`) from PostgreSQL URLs, and use `dsn` (not `broker_instance`) for multi-process `spawn`/`forkserver` workers.
- Use `PostgresQueueOptions` table names `jobs_table`, `stats_table`, and `versions_table` (never legacy pre-0.24 keys). `manage_pool_lifecycle=True` defaults only when `dsn` is provided (caller `broker_options` is not mutated).
- Pass tasks as dotted paths (registered under `fn.__qualname__`, so enqueue `"send_email"` not the full path) or explicit alias tuples `("custom", fn)` / `("custom", "mod.fn")` (preserved on `Worker.functions`).
- Pass lifecycle hooks (`startup`, `shutdown`, `before_process`, `after_process`) as a callable, a bare dotted-path string, or a collection of either (`HookInput`).
- Leave `SAQConfig(enable_otel=None)` to auto-detect `OpenTelemetryPlugin` in `app_config.plugins` during `on_app_init()`, or set `enable_otel=True` when `OpenTelemetryPlugin` is absent or calling `SAQPlugin.get_workers()` directly.
- Inject `TaskQueues` via `NamedDependency[TaskQueues]` (default key `"task_queues"`), handle `job is None` on duplicate `key=` enqueues, and commit app DB transactions immediately after enqueueing because SAQ uses its own pool and can dequeue before `before_send` autocommits.
- Pair `heartbeat >= 60` with `@monitored_job()` for long-running jobs (`HeartbeatManager` flushes every `30.0`s by default; configurable via `enable_heartbeat_manager` and `heartbeat_flush_interval` on `QueueConfig`).
- Protect `web_enabled=True` with `web_guards=[...]`. When `queues_dependency_key` is customized alongside `web_enabled=True`, `SAQPlugin` scopes `task_queues` to `SAQController` via a `Router` to avoid colliding with app-level DI. The `queue_detail` endpoint (`GET {web_path}/api/queues/{queue_id}`) paginates jobs with `FromQuery` parameters `offset` (default `0`) and `limit` (default `10`).
- Set `shutdown_grace_period_s` and `cancellation_hard_deadline_s` on long-running queues, and use `litestar --app app:app workers run [--workers N] [--queues name]` (there is no `--process` flag).

## Install & Key Options

```bash
pip install litestar-saq
pip install "litestar-saq[redis]"     # add [hiredis] for C parser
pip install "litestar-saq[psycopg]"   # PostgreSQL broker
pip install "litestar-saq[http]"      # HTTP broker
pip install "litestar-saq[otel]"      # OpenTelemetry spans
```

Key defaults:

- `SAQConfig`: `queues_dependency_key="task_queues"`, `worker_processes=1`, `web_enabled=False`, `web_path="/saq"`, `web_guards=None`, `use_server_lifespan=False`, `enable_otel=None`, `otel_tracer_name="litestar_saq"`.
- `QueueConfig`: `name="default"`, `concurrency=10`, `separate_process=True`, `enable_heartbeat_manager=True`, `heartbeat_flush_interval=30.0`, `burst=False` (requires `dequeue_timeout > 0`), `timers=None`.
- `Job`: `timeout=10`, `retries=1`, `retry_delay=0.0`, `retry_backoff=False`, `ttl=600`, `heartbeat=0`, `scheduled=0`, `priority=0`, `group_key=None`.

## Example

```python
import msgspec
from litestar import Controller, Litestar, post
from litestar.di import NamedDependency
from litestar.params import JSONBody
from litestar_saq import CronJob, QueueConfig, SAQConfig, SAQPlugin, TaskQueues
from saq.types import Context


class NotificationCreate(msgspec.Struct):
    email: str
    subject: str
    body: str


async def worker_startup(ctx: Context) -> None:
    ctx["mailer"] = object()


async def send_email(ctx: Context, *, recipient: str, subject: str, body: str) -> None:
    _ = (ctx["mailer"], recipient, subject, body)


async def cleanup_sessions(ctx: Context) -> None:
    _ = ctx


class NotificationController(Controller):
    path = "/api/notifications"

    @post("/")
    async def queue_notification(
        self,
        data: JSONBody[NotificationCreate],
        task_queues: NamedDependency[TaskQueues],
    ) -> dict[str, str]:
        job = await task_queues.get("default").enqueue(
            "send_email",
            recipient=data.email,
            subject=data.subject,
            body=data.body,
            timeout=30,
            retries=2,
            key=f"notify-{data.email}",
        )
        return {"status": "queued" if job is not None else "duplicate"}


app = Litestar(
    route_handlers=[NotificationController],
    plugins=[
        SAQPlugin(
            config=SAQConfig(
                use_server_lifespan=True,
                queue_configs=[
                    QueueConfig(
                        name="default",
                        dsn="redis://localhost:6379/0",
                        startup="app.domain.system.tasks.worker_startup",
                        tasks=["app.domain.system.tasks.send_email", "app.domain.system.tasks.cleanup_sessions"],
                        scheduled_tasks=[
                            CronJob(
                                function="app.domain.system.tasks.cleanup_sessions",
                                cron="*/15 * * * *",
                                timeout=120,
                            )
                        ],
                    ),
                ],
            ),
        )
    ],
)
```

For publishing live progress from workers to clients, see `litestar` (WebSockets/Channels). For SQLSpec-backed queues, prefer `litestar-queues`.

## References

| File | Read when |
| --- | --- |
| [Advanced patterns](references/patterns.md) | Tuning heartbeats, retries, job chaining, reapers, priorities, hooks, timers, burst mode, OpenTelemetry, structlog, broker options, or deduplication |
| [Postgres-native sidecar worker](references/postgres-native-sidecar-worker.md) | Designing an application-owned PostgreSQL job table and sidecar worker instead of SAQ or `litestar-queues` |
