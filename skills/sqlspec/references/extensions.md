# Extensions & Litestar Integration

- [Litestar Plugin (2.23+ & 3.0)](#litestar-plugin-223--30)
- [Dependency Injection & Handlers](#dependency-injection--handlers)
- [Session Stores & Adapter Resolution](#session-stores--adapter-resolution)
- [Lifespan, Replicas, Tenancy & Correlation](#lifespan-replicas-tenancy--correlation)
- [EXPLAIN Builder & Default Exception Handlers](#explain-builder--default-exception-handlers)

For sibling frameworks see [fastapi-integration.md](fastapi-integration.md), [flask-integration.md](flask-integration.md), [starlette-integration.md](starlette-integration.md), and [commit-modes.md](commit-modes.md).

## Litestar Plugin (2.23+ & 3.0)

`SQLSpecPlugin` inherits `InitPlugin` (`0.78.0`) and accepts a `SQLSpec` registry, a single adapter config, or a sequence of configs:

```python
from litestar import Litestar
from sqlspec import SQLSpec
from sqlspec.adapters.asyncpg import AsyncpgConfig
from sqlspec.extensions.litestar import SQLSpecPlugin

config = AsyncpgConfig(
    connection_config={"dsn": "postgresql://localhost/app"},
    extension_config={"litestar": {"commit_mode": "autocommit"}},
)
sqlspec = SQLSpec()
sqlspec.add_config(config)
app = Litestar(route_handlers=[...], plugins=[SQLSpecPlugin(sqlspec=sqlspec)])
```

As of `0.78.0`, `sqlspec.extensions.litestar` feature-detects Litestar 2.23+ and Litestar 3.0: on Litestar 3.0, it registers `Provider(..., sync_to_thread=False)`, app-scoped sync pool lookups when `"app"` scope is enabled, `ASGIConnection` wrappers instead of `Scope` injection, and automatic typed dependency providers for unique concrete pool, connection, and driver types (skipping `object`, `Any`, `NoneType`, unions, shared types across configs, and existing keys).

## Dependency Injection & Handlers

```python
from litestar import get, post
from sqlspec.adapters.asyncpg import AsyncpgDriver


@get("/users")
async def list_users(db_session: AsyncpgDriver) -> list[dict[str, object]]:
    return await db_session.select("SELECT * FROM users")


@post("/users")
async def create_user(db_session: AsyncpgDriver, data: UserCreate) -> dict[str, object]:
    result = await db_session.execute(
        "INSERT INTO users (name, email) VALUES ($1, $2) RETURNING id",
        data.name,
        data.email,
    )
    return {"id": result.last_inserted_id}
```

Provider helpers in `sqlspec.extensions.litestar.providers` use `provide_db_session*`, `provide_db_connection*`, and `db_*_provider_maker`. `sqlspec.extensions.litestar.handlers.__all__` exports `db_replica_connection_provider_maker`, `db_replica_pool_provider_maker`, `db_replica_session_provider_maker`, and `db_routing_session_provider_maker` (`0.77.0+`).

## Session Stores & Adapter Resolution

Construct adapter-local Litestar session stores explicitly from the same config; `SQLSpecPlugin` does not auto-select a session backend:

```python
from sqlspec.adapters.asyncpg.litestar import AsyncpgStore

store = AsyncpgStore(config)
```

Extension code resolves adapter metadata via `resolve_adapter_name(config)` and `resolve_extension_store_class(config, extension=..., store_attr=..., store_suffix=...)` in `sqlspec.utils.adapters` (`ClassVar` fields: `adapter_name`, `litestar_store_class`, `events_store_class`, `adk_store_class`, `adk_memory_store_class`).

## Lifespan, Replicas, Tenancy & Correlation

Key `extension_config["litestar"]` options:

- **Commit modes**: `"autocommit"` (default), `"autocommit_include_redirect"`, `"manual"` (required for BigQuery). See [commit-modes.md](commit-modes.md).
- **Dishka / custom DI**: set `"disable_di": True, "manage_lifespan": True` (`manage_lifespan` defaults to `not disable_di`) so pool shutdown still runs.
- **Replicas & primary pinning**: `enable_routing_middleware`, `default_routing_mode`, `routing_header`, `primary_pin_cookie`, `primary_pin_secret`, `replica_session_key`, `replica_connection_key`, `replica_pool_key`, `routing_session_key` (`sign_primary_pin` / `verify_primary_pin`).
- **Tenant isolation**: `SQLSpecTenantMiddleware`, `TenantContext`, `TenantResolutionSettings`, `resolve_litestar_tenant`, `set_request_tenant`, `require_tenant`, `tenant_bypass`.
- **Cursors**: `pagination_cursor_secret`, `pagination_cursor_ttl`, `pagination_cursor_encrypted`.
- **Correlation**: `enable_correlation_middleware=True`, `correlation_header="x-request-id"`, `correlation_headers`, `auto_trace_headers=True` (deduplicated across configs).

## EXPLAIN Builder & Default Exception Handlers

```python
from sqlspec.builder import Explain

explain = Explain("SELECT * FROM users", dialect="postgres").analyze().verbose().format("json").build()
```

PostgreSQL supports `ANALYZE`/buffers/timing/JSON; MySQL supports JSON/TREE; SQLite emits `QUERY PLAN` text.

`SQLSpecPlugin` registers default Litestar exception handlers unless already overridden: `NotFoundError` -> `404`, `IntegrityError` (including `UniqueViolationError`, `ForeignKeyViolationError`, `NotNullViolationError`, `CheckViolationError`) -> `409`. Note `select_one()` raises `NotFoundError` (0 rows) or `ValueError` (>1 row); `select_one_or_none()` raises `MultipleResultsFoundError` (>1 row).
