# Postgres-Native Sidecar Worker

- [When this fits](#when-this-fits)
- [Component split](#component-split)
- [Schema](#schema)
- [TaskService contract](#taskservice-contract)
- [WorkerSidecar](#workersidecar)
- [Frontend channel updates](#frontend-channel-updates)
- [Worker loop and shutdown](#worker-loop-and-shutdown)
- [Plugin, decorator, and routing](#plugin-decorator-and-routing)
- [Guardrails](#guardrails)

> Prefer `litestar-queues` for SQLSpec-backed durable queues, workers, schedules, heartbeats, and Channels event streams. Use this pattern only when the project explicitly owns its own queue schema and worker loop.

Do not use `from __future__ import annotations` in modules defining `@task`-decorated functions when the decorator inspects signatures at registration time.

## When this fits

| Factor | SAQ | Custom PG-native |
| --- | --- | --- |
| Maintained queue & retry semantics | Yes | No (project-owned) |
| Web dashboard / retry UI | Yes (`web_enabled=True`) | No |
| `LISTEN/NOTIFY` + `FOR UPDATE SKIP LOCKED` | Yes (PG broker) | Yes |
| Business write + outbox in one transaction | No | Yes |
| Project-owned schema / execution routing | No | Yes (`local` / `cloudrun` / `immediate`) |
| High-throughput general queue | Yes | Usually no (PG row contention) |

## Component split

- `TaskService`: SQL state transitions (enqueue, dedupe, claim, complete, fail, cancel, stale requeue, schedule successor, `pg_notify`).
- `Worker`: discovery, polling fallback, `FOR UPDATE SKIP LOCKED` claims, timeouts, retries, log flushing, shutdown.
- `WorkerSidecar`: daemon thread with its own asyncio loop and one raw `asyncpg` connection for `LISTEN/NOTIFY`, batched heartbeats, claim-loss detection, channel publishing, and reconnect supervision.
- `WorkerPlugin`: thin Litestar `InitPlugin` wiring DI, discovery, schedule sync, and optional in-process worker startup on worker replicas only.
- Execution backends: external dispatch (e.g., persist row first, dispatch Cloud Run Job, store execution ref in `metadata`).

## Schema

Add indexes for `(status, execution_target, scheduled_at, priority, created_at)`, `key`, and stale-running lookups on `heartbeat_at`:

```sql
CREATE TABLE job (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    key              TEXT UNIQUE,
    function         TEXT NOT NULL,
    data             JSONB NOT NULL DEFAULT '{}'::jsonb,
    status           TEXT NOT NULL DEFAULT 'pending',
    priority         INT NOT NULL DEFAULT 0,
    retry_count      INT NOT NULL DEFAULT 0,
    max_retries      INT NOT NULL DEFAULT 3,
    execution_target TEXT NOT NULL DEFAULT 'local',
    scheduled_at     TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at       TIMESTAMPTZ,
    completed_at     TIMESTAMPTZ,
    heartbeat_at     TIMESTAMPTZ,
    error            TEXT,
    result           JSONB,
    metadata         JSONB NOT NULL DEFAULT '{}'::jsonb
);
```

## TaskService contract

Fence every running-state update by both `status = 'running'` and `retry_count = :expected_retry_count` so a late worker cannot overwrite a newer retry.

- `create_task`: clear reusable dedupe keys on terminal rows, handle `UniqueViolationError` by re-reading the winner, persist before external dispatch, and emit `pg_notify` after commit.
- `get_pending_tasks`: read ready rows without locks (`ORDER BY priority DESC, created_at ASC LIMIT :limit`).
- `claim_task`: lock one row in a transaction with `FOR UPDATE SKIP LOCKED`, set `status = 'running'`, `started_at = NOW()`, `heartbeat_at = NOW()`, and return the claimed row with `retry_count`.
- `complete_task`: update `status = 'completed'` fenced on `status = 'running'` and `retry_count`.
- `fail_task`: atomically requeue or fail:

```sql
UPDATE job
SET status = CASE WHEN retry_count < max_retries AND :retry THEN 'pending' ELSE 'failed' END,
    retry_count = CASE WHEN retry_count < max_retries AND :retry THEN retry_count + 1 ELSE retry_count END,
    started_at = CASE WHEN retry_count < max_retries AND :retry THEN NULL ELSE started_at END,
    completed_at = CASE WHEN retry_count >= max_retries OR NOT :retry THEN NOW() ELSE completed_at END,
    error = :error
WHERE id = :task_id AND status = 'running' AND retry_count = :expected_retry_count;
```

- `requeue_stale_running`: run at startup and periodically; treat `heartbeat_at IS NULL` or expired timestamps as stale, incrementing `retry_count` or marking failed when exhausted.

## WorkerSidecar

The sidecar prevents blocked worker tasks from starving heartbeats, wakeups, or channel events:

- Keep active `(job_id, retry_count)` pairs and optional `beat("detail")` payloads under a thread lock.
- Serialize every `asyncpg` operation (`add_listener`, `fetch`, `pg_notify`) with an `asyncio.Lock`.
- Supervise reconnects with exponential backoff and reinstall `LISTEN` callbacks after reconnect.
- On each tick, snapshot active jobs and execute one fenced batch update:

```sql
UPDATE job
SET heartbeat_at = :now,
    metadata = CASE
        WHEN updates.progress_at IS NULL THEN metadata
        ELSE coalesce(metadata, '{}'::jsonb) ||
             jsonb_build_object('progress', jsonb_build_object('at', updates.progress_at, 'detail', updates.progress_detail))
    END
FROM (
    SELECT unnest(:job_ids::uuid[]) AS id,
           unnest(:retry_counts::int[]) AS retry_count,
           unnest(:progress_ats::timestamptz[]) AS progress_at,
           unnest(:progress_details::text[]) AS progress_detail
) AS updates
WHERE job.id = updates.id AND job.retry_count = updates.retry_count AND status = 'running'
RETURNING job.id;
```

Clear only progress beats included in the snapshot. Any submitted job ID missing from `RETURNING` increments a miss count; fire claim-loss callbacks after repeated misses and reset counts for returned IDs.

## Frontend channel updates

Reuse the web app's channel names and payload format via a thin adapter:

```python
from collections.abc import Iterable


class SidecarChannelsBackend:
    """Channels backend adapter publishing through the worker sidecar."""

    def __init__(self, sidecar: object) -> None:
        self.sidecar = sidecar

    async def publish(self, data: bytes, channels: Iterable[str]) -> None:
        await self.sidecar.publish(data, channels)
```

Bind worker-scoped publishers to `SidecarChannelsBackend` before starting tasks (including in one-shot external workers), and tear down in `finally`.

## Worker loop and shutdown

1. **Startup**: build worker DI container and DB session config, register the `LISTEN` callback (`loop.call_soon_threadsafe(notification_event.set)`), start sidecar, load task registry, requeue stale running jobs.
2. **Loop**: `get_pending_tasks` -> `claim_task` -> `sidecar.register_job` -> bind `beat()` sink -> run with `asyncio.wait_for(..., timeout=...)` -> `complete_task` or `fail_task` -> always unregister, flush logs, clear context. Wait on shutdown event, notification event, or fallback poll timeout.
3. **Shutdown**: stop the sidecar **before** nulling active heartbeats (otherwise a tick can rewrite a fresh timestamp), allow graceful completion, cancel after deadline, flush logs, and close the worker DI container.

## Plugin, decorator, and routing

- Keep `WorkerPlugin(InitPlugin)` thin: register `task_service` DI, sync schedules, and set `start_worker=True` only on dedicated worker replicas.
- `@task(name=None, *, priority=0, timeout=300, retries=3, execution_target=None, cron=None, interval=None, timezone="UTC", max_instances=1)` registers tasks into job/schedule registries and returns a callable wrapper with `.enqueue()`.
- Resolution order for `execution_target`: explicit call > runtime override > decorator default > settings default (`"immediate"` runs inline without a DB row; `"local"` persists for workers; `"cloudrun"` persists first, dispatches one-shot job, and records execution metadata).
- One-shot external workers must claim via `TaskService.claim_task(job_id)`, start a sidecar, wire claim-loss cancellation and channel publishing, complete/fail using claimed `retry_count`, and stop the sidecar in `finally`.
- Sync schedules on startup by cancelling stale pending scheduled rows and clearing old terminal keys before inserting successor rows.

## Guardrails

- Do not mix SAQ APIs (`ctx`, `QueueConfig`, `CronJob`, `litestar workers run`) with this pattern.
- Fence every running-state mutation by `retry_count`.
- Stop the sidecar before clearing heartbeats on shutdown.
- Serialize single-connection `asyncpg` calls with `asyncio.Lock` and reinstall `LISTEN` handlers after reconnect.
- Keep fallback polling alongside `LISTEN/NOTIFY`; notifications are an optimization, not the sole wakeup path.

See the `litestar` skill for settings patterns and `sqlspec` for async service base classes.
