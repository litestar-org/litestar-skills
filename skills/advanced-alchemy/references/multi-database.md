# Multi-Database Configuration

- [Bind-Key Model](#bind-key-model)
- [Registering and Looking Up Multiple Configs](#registering-and-looking-up-multiple-configs)
- [Async + Sync Mixes and Pooling](#async--sync-mixes-and-pooling)
- [Metadata and Migrations](#metadata-and-migrations)
- [Common Pitfalls](#common-pitfalls)

Use `bind_key` for **separate logical databases** (e.g. primary + analytics). For read replicas of one database, use `RoutingConfig` in [replicas.md](replicas.md).

## Bind-Key Model

Every `SQLAlchemyAsyncConfig` / `SQLAlchemySyncConfig` has `bind_key: str | None = None`. Passing a sequence of configs stores them keyed by `bind_key` (`None` maps to `"default"`). Duplicate keys raise `ImproperConfigurationError`.

Constructor keywords differ by framework:

- Litestar: `SQLAlchemyPlugin(config=[primary, analytics])`
- FastAPI / Flask / Starlette: `AdvancedAlchemy(config=[primary, analytics], app=app)`
- Sanic: `AdvancedAlchemy(sqlalchemy_config=[primary, analytics], sanic_app=app)`

## Registering and Looking Up Multiple Configs

```python
from advanced_alchemy.extensions.starlette import AdvancedAlchemy, EngineConfig, SQLAlchemyAsyncConfig

primary = SQLAlchemyAsyncConfig(
    connection_string="postgresql+asyncpg://app:app@primary:5432/orders",
    commit_mode="autocommit",
    engine_config=EngineConfig(pool_size=20, max_overflow=10),
)
analytics = SQLAlchemyAsyncConfig(
    connection_string="postgresql+asyncpg://reader:reader@warehouse:5432/analytics",
    commit_mode="manual",
    engine_config=EngineConfig(pool_size=5, max_overflow=2),
    bind_key="analytics",
)
extension = AdvancedAlchemy(config=[primary, analytics])

analytics_cfg = extension.get_config("analytics")
get_analytics_session = extension.provide_session(key="analytics")
get_analytics_engine = extension.provide_engine(key="analytics")
```

- FastAPI / Starlette: `get_config(key)`, `get_async_config(key)`, `get_sync_config(key)`, `provide_session(key)`, `provide_engine(key)`.
- Flask: `get_sync_session(bind_key)` / `get_async_session(bind_key)`.
- Litestar: give each config unique `session_dependency_key` and `engine_dependency_key` (e.g. `"reporting_session"`, `"reporting_engine"`).

When `key=None` and only one config is registered, lookup falls back to that config.

## Async + Sync Mixes and Pooling

You can mix `SQLAlchemyAsyncConfig` and `SQLAlchemySyncConfig` in one sequence (e.g. async `asyncpg` primary + sync `psycopg` analytics in a threadpool). Use `get_async_config(key)` / `get_sync_config(key)` for narrowed static types.

Each config owns an independent `EngineConfig` and connection pool. Size pools and `pool_recycle` independently per database (larger pool for high-concurrency OLTP primary; smaller pool tuned for concurrent slow queries on analytics).

## Metadata and Migrations

Set `__bind_key__ = "analytics"` on the model class or pass `metadata=metadata_registry.get("analytics")` to the config. Configure an explicit `Alembic*Config(script_location=...)` per bind and pass `--bind-key analytics` on CLI commands (`init` and `drop-all` iterate all configs when omitted; ordinary migration commands target one).

## Common Pitfalls

- **Forgetting `bind_key` on the second config**: both default to `"default"` and raise `ImproperConfigurationError`.
- **No cross-bind transactions**: committing on `primary` never commits `analytics`; use outbox/saga or explicit 2PC if atomicity is required.
- **Per-bind `commit_mode`**: keep read-only analytics binds on `commit_mode="manual"` and write binds on `"autocommit"`; see [commit-modes.md](commit-modes.md).
