# Storage Backends

- [Backend Selection](#backend-selection)
- [SQLSpec Backend](#sqlspec-backend)
- [Advanced Alchemy Backend](#advanced-alchemy-backend)
- [Redis and Valkey Backends](#redis-and-valkey-backends)
- [Pagination and Custom Backend Fencing](#pagination-and-custom-backend-fencing)

## Backend Selection

| Need | `QueueConfig.queue_backend` | Import |
| --- | --- | --- |
| Dev / single-process default | `"ephemeral"` | Core (`sqlite3`) |
| Same-process unit tests | `"memory"` (`InMemoryQueueBackend`) | Core (`litestar_queues`) |
| SQLSpec SQL persistence | `SQLSpecBackendConfig(...)` | `litestar_queues.backends.sqlspec` |
| Advanced Alchemy | `SQLAlchemyBackendConfig(...)` | `litestar_queues.backends.advanced_alchemy` |
| Redis / Valkey | `RedisBackendConfig(...)` / `ValkeyBackendConfig(...)` | `litestar_queues.backends.redis` / `.valkey` |

Use `queue_backend="memory"` with `execution_backend="immediate"` to drive real `QueueService` execution in unit tests instead of mocking `BaseQueueBackend`.

## SQLSpec Backend

Choose package-managed (`manage_schema=True`, default) or app-managed (`manage_schema=False`) schema setup:

```python
from sqlspec.adapters.asyncpg import AsyncpgConfig

from litestar_queues import QueueConfig
from litestar_queues.backends.sqlspec import SQLSpecBackendConfig, SQLSpecWorkerWakeupConfig
from litestar_queues.backends.sqlspec.extension import configure_queue_migration_extension

package_managed = QueueConfig(
    queue_backend=SQLSpecBackendConfig(
        sqlspec_config=AsyncpgConfig(
            connection_config={"dsn": "postgresql://postgres:postgres@127.0.0.1:5432/app"},
            extension_config={"events": {"queue_table": "event_queue"}},
        ),
        queue_table_name="queue_task",
        event_history_table_name="queue_task_event_history",
        worker_wakeups=SQLSpecWorkerWakeupConfig(queue_table_name="event_queue"),
        native_uuid_id=True,
        manage_schema=True,
        terminal_ttl=30 * 24 * 60 * 60,
    ),
    execution_backend="local",
)

app_managed = AsyncpgConfig(
    connection_config={"dsn": "postgresql://postgres:postgres@127.0.0.1:5432/app"},
    migration_config={"script_location": "migrations"},
)
configure_queue_migration_extension(
    app_managed,
    queue_table_name="queue_task",
    event_history_enabled=True,
    event_history_table_name="queue_task_event_history",
    maintenance_coordination="advisory_lock",
)
```

Key SQLSpec behaviors and guardrails:

- **Migrations**: `migration_mode="reconcile"` (default, requires `sqlspec>=0.72.2`) runs additive reconciliation across queue, event-history, maintenance, and reservation tables; pass `migration_mode="versioned"` for `0001_create_queue_tasks`.
- **Pool validation**: `validate_queue_sqlspec_config` checks `sqlspec=`, `sqlspec_config=`, and `heartbeat_pool_config=`, rejecting `is_replica=True` and `driver_features["tenant_strategy"]`. Pre-opened pools passed into `SQLSpecQueueBackend` are left open on `close()`.
- **Maintenance coordination**: `maintenance_coordination="table"` (default) uses `queue_maintenance`. `"advisory_lock"` uses PostgreSQL session advisory locks (`ADVISORY_LOCK_ADAPTERS = {"asyncpg", "psycopg", "psqlpy"}`), skips `queue_maintenance` DDL across `create_schema()`, `0001_create_queue_tasks`, and `reconcile`, and multiplexes active advisory locks on one shared coordination session per `SQLSpecQueueBackend` that closes when the last lock releases or expires (releasing locks with `pg_advisory_unlock_all()` on reset or cancellation so pooled connections never return holding locks). Pass `maintenance_coordination="advisory_lock"` to `configure_queue_migration_extension(...)` as well.
- **Native UUID IDs & custom stores**: `native_uuid_id=True` stores task IDs as native `UUID` columns on supported dialects (PostgreSQL, CockroachDB, DuckDB, SQL Server, SQLite) and raises `QueueConfigurationError` on MySQL, Oracle, Spanner, and `arrow_odbc`. Supply `queue_store_class` for custom `SQLSpecQueueStore` subclasses.
- **PostgreSQL heartbeat locking**: Batched heartbeat touches sort by `task_id`, and `PostgresQueueStore.bulk_touch_heartbeats` locks rows with `ORDER BY id ASC FOR NO KEY UPDATE SKIP LOCKED` plus a non-locking ownership check for omitted rows. Temporarily locked rows are omitted from both `touched_task_ids` and `missed_task_ids` so they do not block the heartbeat pool or trigger false claim loss.
- **Event history extras**: `SQLSpecBackendConfig` inherits `EventHistoryConfig.extra_columns` when its own `event_history_extra_columns` tuple is empty and raises `QueueConfigurationError` if both are non-empty and differ.
- **Wakeups & TTL**: `worker_wakeups` defaults to `SQLSpecWorkerWakeupConfig` (`notify_queue` on PostgreSQL, `poll_queue` on DuckDB); set `worker_wakeups=None` for Cloud Tasks. `terminal_ttl` configures filtered row expiration on CockroachDB and Cloud Spanner and serves as default `WorkerConfig.terminal_retention`.
- **Threaded heartbeat**: Async SQLSpec adapters require `heartbeat_pool_config=` when `WorkerConfig(threaded_heartbeat=True)` is enabled so the daemon thread owns an isolated pool and event loop.
- Never drop `queue_task_reservation`; it holds `unique_until="forever"` reservations.

## Advanced Alchemy Backend

```python
from advanced_alchemy.extensions.litestar import SQLAlchemyAsyncConfig

from litestar_queues import QueueConfig
from litestar_queues.backends.advanced_alchemy import SQLAlchemyBackendConfig

alchemy_queue = QueueConfig(
    queue_backend=SQLAlchemyBackendConfig(
        sqlalchemy_config=SQLAlchemyAsyncConfig(connection_string="sqlite+aiosqlite:///queue.db"),
        worker_wakeups=False,
    ),
)
```

- Requires `advanced-alchemy>=1.13.0rc1` and `sqlalchemy>=2.0.41`.
- Default model classes (`QueueTaskModel`, `QueueEventHistoryModel`, `QueueMaintenanceModel`, `QueueTaskReservationModel`) are required; passing `None` for any `*_model_class` raises `QueueConfigurationError`.
- Compose `QueueTaskModelMixin`, `QueueEventHistoryModelMixin`, `QueueMaintenanceModelMixin`, and `QueueTaskReservationModelMixin` for custom ORM models. `dispatch_checked_at` and maintenance `expires_at` use `DateTimeUTC(fsp=6)` for microsecond lease precision on MySQL, MariaDB, and Oracle.
- `SQLAlchemyBackend` does not support `WorkerConfig(threaded_heartbeat=True)` (raises `QueueConfigurationError`).

## Redis and Valkey Backends

```python
from litestar_queues import QueueConfig
from litestar_queues.backends.redis import RedisBackendConfig
from litestar_queues.backends.valkey import ValkeyBackendConfig

redis_queue = QueueConfig(
    queue_backend=RedisBackendConfig(
        url="redis://localhost:6379/0",
        key_prefix="litestar_queues",
        worker_wakeups=True,
        terminal_ttl=7 * 24 * 60 * 60,
    ),
)

valkey_queue = QueueConfig(
    queue_backend=ValkeyBackendConfig(
        url="valkey://localhost:6379/0",
        key_prefix="litestar_queues",
        worker_wakeups=True,
    ),
)
```

- Both encode JSON with `msgspec` using Litestar's default serializer (`UUID`, `Decimal`, `Path`, RFC 3339 `datetime`) and run Lua scripts via `EVALSHA` with partial `NOSCRIPT` pipeline retries.
- `terminal_ttl` sets atomic `PEXPIRE` on terminal tasks and opportunistically prunes secondary indexes.
- Call `await backend.rebuild_maintenance_indexes()` after backfilling keys or upgrading pre-0.15.0 Redis/Valkey data.
- Neither Redis nor Valkey supports `WorkerConfig(threaded_heartbeat=True)`.

## Pagination and Custom Backend Fencing

`await queue_service.list_tasks(...)` returns `TaskListPage` (`items`, `limit`, `offset`, `total`, and `has_more`) ordered deterministically by `(created_at DESC, id DESC)`. Use `await queue_service.get_task_by_key(key)` to look up a record by identity key.

`BaseQueueBackend.acquire_maintenance` returns `True` and extends the lease deadline when reacquired with the holding token. Custom `BaseQueueBackend` subclasses overriding terminal/retry writes must accept the attempt-fencing keyword arguments added for external reconciliation:

- `fail_task(..., *, retry=True, expected_retry_count=None, retry_at=None, queued_at=None, expected_execution_ref=None, expected_status="running", clear_execution_ref=False)`
- `complete_task(..., *, result=None, expected_retry_count=None, expected_execution_ref=None)`
- `cancel_task(..., *, include_running=False, expected_retry_count=None, expected_execution_ref=None)`
- Also implement `clear_execution_ref`, `replace_execution_ref`, and fenced `claim_task(expected_retry_count=..., expected_execution_ref=...)` for external transports. Reuse `is_dispatch_reservation_stale` from `litestar_queues.backends.base` when checking temporary dispatch leases.
