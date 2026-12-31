# SAQ Advanced Patterns

- [Heartbeat and monitored jobs](#heartbeat-and-monitored-jobs)
- [Retries and dead-letter handling](#retries-and-dead-letter-handling)
- [Job chaining and fan-out](#job-chaining-and-fan-out)
- [Abandoned job reaper](#abandoned-job-reaper)
- [Multiple queues and priorities](#multiple-queues-and-priorities)
- [Hooks, timers, shutdown, and burst mode](#hooks-timers-shutdown-and-burst-mode)
- [OpenTelemetry and structlog](#opentelemetry-and-structlog)
- [Broker options](#broker-options)
- [Job deduplication](#job-deduplication)

## Heartbeat and monitored jobs

`heartbeat` is the maximum silence before SAQ marks an active job stuck (`0` disables it), not the touch interval. `Worker` starts a background `HeartbeatManager` (`enable_heartbeat_manager=True`, `heartbeat_flush_interval=30.0`s by default on `QueueConfig` and `Worker`) and injects `ctx["heartbeat_manager"]`. Separate-process workers stop it via `astop()`; `HeartbeatManager` accepts an optional `loop` to flush async broker updates safely. PostgreSQL batch updates restrict `WHERE key = %(key)s AND status = 'active'`.

Set `heartbeat >= 60` (above the `30.0`s flush interval; `120` is a safe baseline) and decorate long-running tasks with `@monitored_job()`:

```python
from litestar_saq import monitored_job
from saq.types import Context


@monitored_job()
async def export_report(ctx: Context, *, export_id: int) -> dict[str, int]:
    return {"export_id": export_id}
```

Without an explicit decorator `interval`, `@monitored_job()` uses half the job's `heartbeat` threshold floored at `1.0`s (`MIN_HEARTBEAT_INTERVAL`), or `5.0`s (`DEFAULT_HEARTBEAT_INTERVAL`) when disabled. Enqueue with `heartbeat=120, timeout=700`. Call `await ctx["job"].update()` manually only when task progress itself defines touch points.

## Retries and dead-letter handling

Use native SAQ retry fields instead of custom attempt counters:

```python
await queue.enqueue(
    "send_notification",
    user_id=user_id,
    timeout=30,
    retries=5,
    retry_delay=2.0,
    retry_backoff=60.0,
)
```

`retry_backoff=True` enables exponential backoff with jitter; a float caps the delay. Inspect and retry failed jobs with `Status.FAILED`:

```python
from saq import Job, Queue, Status


async def get_failed_jobs(queue: Queue) -> list[Job]:
    return [job async for job in queue.iter_jobs(statuses=[Status.FAILED])]


async def retry_job(queue: Queue, job_id: str) -> None:
    job = await queue.job(job_id)
    if job and job.status == Status.FAILED:
        await job.retry("manual retry")
```

## Job chaining and fan-out

SAQ populates `ctx["worker"]` and `ctx["job"]` (plus `ctx["heartbeat_manager"]` from `litestar-saq`), not `ctx["queue"]`. Access the queue via `ctx["worker"].queue` or `ctx["job"].queue`:

```python
import asyncio
from saq import Queue
from saq.job import TERMINAL_STATUSES, Status
from saq.types import Context


async def chain_next(ctx: Context, *, record_id: int) -> None:
    queue: Queue = ctx["worker"].queue
    await queue.enqueue("step_two", record_id=record_id, timeout=120)


async def fan_out(ctx: Context, *, batch_ids: list[int]) -> None:
    queue: Queue = ctx["worker"].queue
    await asyncio.gather(*[queue.apply("process_item", item_id=i, timeout=60) for i in batch_ids])
```

To supersede an in-flight keyed job, fetch `existing = await queue.job(key)`, call `await queue.abort(existing, error="...")` when `existing.status not in TERMINAL_STATUSES`, then enqueue the replacement and poll `await child.refresh()` until `child.status in TERMINAL_STATUSES` (`{Status.COMPLETE, Status.FAILED, Status.ABORTED}`).

## Abandoned job reaper

When DB rows mirror job state, schedule a `CronJob` that checks `UNSUCCESSFUL_TERMINAL_STATUSES` (`{Status.FAILED, Status.ABORTED}`):

```python
from saq import Queue
from saq.job import UNSUCCESSFUL_TERMINAL_STATUSES
from saq.types import Context


async def reap_abandoned(ctx: Context) -> None:
    job = ctx.get("job")
    if job is None:
        return
    queue: Queue = job.queue
    for record_id in await load_executing_ids():
        queued = await queue.job(f"report-{record_id}")
        if queued is None or queued.status in UNSUCCESSFUL_TERMINAL_STATUSES:
            await mark_record_failed(record_id)
```

## Multiple queues and priorities

Configure separate `QueueConfig` entries for isolated concurrency pools (`name="high"`, `name="low"`). On PostgreSQL, a single queue also supports `priority` (lower integers dequeue first within `PostgresQueueOptions.priorities`, default `(0, 32767)`) and `group_key` (at most one active job per group):

```python
await queue.enqueue(
    "sync_tenant",
    tenant_id=tenant_id,
    priority=10,
    group_key=f"tenant:{tenant_id}",
    timeout=300,
)
```

## Hooks, timers, shutdown, and burst mode

Built-in hooks are exported from both `litestar_saq` and `litestar_saq.hooks`: `startup_logger`, `shutdown_logger`, `before_process_logger`, `after_process_logger`, `timing_before_process`, and `timing_after_process` (using `time.perf_counter()`).

```python
from litestar_saq import (
    QueueConfig,
    after_process_logger,
    before_process_logger,
    shutdown_logger,
    startup_logger,
    timing_after_process,
    timing_before_process,
)

queue_config = QueueConfig(
    dsn="redis://localhost:6379/0",
    startup=startup_logger,
    shutdown="litestar_saq.hooks.shutdown_logger",
    before_process=[timing_before_process, before_process_logger],
    after_process=[timing_after_process, after_process_logger],
)
```

`HookInput` accepts a callable, a bare dotted-path string, or a collection of either. Wrap custom hooks around `structlog.contextvars.clear_contextvars()`, log `Status.FAILED`/`Status.ABORTED` at `ERROR`/`WARNING` (built-in `after_process_logger` logs at `DEBUG`), and remove per-job scratch directories off-loop via `anyio.to_thread.run_sync`.

`QueueConfig` forwards these worker controls:

- `timers`: `PartialTimersDict` with `"schedule"` (`1`), `"worker_info"` (`10`), `"sweep"` (`60`), `"abort"` (`1`).
- `shutdown_grace_period_s`: seconds to let active jobs finish before cancellation.
- `cancellation_hard_deadline_s`: seconds to wait after cancellation (SAQ default `1.0`s).
- `poll_interval`: when `> 0.0` on PostgreSQL, polls instead of `LISTEN/NOTIFY` (`0.0` default).
- `burst=True`: drains queued jobs (up to `max_burst_jobs`) and exits; requires `dequeue_timeout > 0`.

## OpenTelemetry and structlog

- **OpenTelemetry (`litestar-saq[otel]`)**: `SAQPlugin.on_app_init()` calls `SAQConfig.should_enable_otel(plugins=app_config.plugins)`, so `enable_otel=None` (default) auto-detects `OpenTelemetryPlugin`. Set `enable_otel=True` when `OpenTelemetryPlugin` is absent or calling `SAQPlugin.get_workers()` directly. Wrap queues with `InstrumentedQueue` from `litestar_saq.instrumentation` (shallow-copies caller `meta` before writing `meta["_otel_context"]`) or call `inject_trace_context(job)` in `before_enqueue` to propagate trace context.
- **Structlog**: When installed, `Worker` binds `worker_id`, `queue_name`, `concurrency`, `separate_process`, and `QueueConfig.metadata` keys prefixed with `worker_meta_` into `structlog.contextvars`. Route `litestar_saq.decorators`, `litestar_saq.hooks`, and `saq` loggers through Litestar's `queue_listener` handler.

## Broker options

Each `QueueConfig` accepts either `dsn` or `broker_instance` (never both or neither). Use `dsn` for multi-process `spawn`/`forkserver` workers; `prepare_config_for_spawn()` rejects `broker_instance`-only queues.

### PostgreSQL (`litestar-saq[psycopg]`)

Accepts `postgresql://` and `postgres://` DSNs (strip `+psycopg` / `+asyncpg` from SQLAlchemy URLs). Use `saq>=0.24` table names (`jobs_table`, `stats_table`, `versions_table`). `QueueConfig` defaults `manage_pool_lifecycle=True` only for `dsn` (not caller-supplied `broker_instance`), preserves caller `broker_options`, and sets `autocommit=True` on `psycopg_pool.AsyncConnectionPool`.

```python
from litestar_saq import PostgresQueueOptions, QueueConfig

pg_queue = QueueConfig(
    name="default",
    dsn="postgresql://localhost/app",
    broker_options=PostgresQueueOptions(
        jobs_table="saq_jobs",
        stats_table="saq_stats",
        versions_table="saq_versions",
        min_size=2,
        max_size=10,
        saq_lock_keyspace=1,
        priorities=(0, 32767),
        swept_error_message="swept",
    ),
    broker_instance_options={"max_idle": 300.0},
    shutdown_grace_period_s=60,
    cancellation_hard_deadline_s=10,
)
```

PostgreSQL `queue.enqueue()` commits on SAQ's own pool and is not atomic with app ORM sessions; use a project-owned outbox when writes must commit together.

### Redis (`litestar-saq[redis]`)

```python
from litestar_saq import QueueConfig, RedisQueueOptions

redis_queue = QueueConfig(
    name="default",
    dsn="redis://localhost:6379/0",
    broker_options=RedisQueueOptions(max_concurrent_ops=20, swept_error_message="swept"),
    broker_instance_options={"socket_connect_timeout": 5},
)
```

### HTTP (`litestar-saq[http]`)

```python
from litestar_saq import HttpQueueOptions, QueueConfig

http_queue = QueueConfig(
    name="default",
    dsn="https://queue.example.com",
    broker_options=HttpQueueOptions(
        max_retries=3,
        retry_delay=1.0,
        retry_backoff=2.0,
        retry_jitter=True,
        swept_error_message="swept",
    ),
)
```

`HttpQueueOptions` also accepts `session_callback` (async factory returning an `aiohttp.ClientSession`).

## Job deduplication

Use stable `key=` values (`enqueue()` returns `None` while the key is occupied):

- Per-user sync: `key=f"sync-user-{user_id}"`
- Per-resource reindex: `key=f"reindex-doc-{doc_id}"`
- Time-windowed report: `key=f"report-{org_id}-{datetime.now(UTC):%Y%m%d%H}"`
