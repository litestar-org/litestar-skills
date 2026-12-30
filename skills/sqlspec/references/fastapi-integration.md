# FastAPI Integration

- [Install & Setup](#install--setup)
- [Config Keys (`extension_config["fastapi"]`)](#config-keys-extension_configfastapi)
- [Session & Connection Injection](#session--connection-injection)
- [Filter Dependencies (`provide_filters`)](#filter-dependencies-provide_filters)
- [Multi-Bind & Migrations](#multi-bind--migrations)

`sqlspec.extensions.fastapi.SQLSpecPlugin` subclasses the Starlette plugin (see [starlette-integration.md](starlette-integration.md)) and adds `Depends`-based session and OpenAPI-aware filter providers.

## Install & Setup

Install `sqlspec[fastapi,<adapter>]` (pulls in `starlette`). Either wire eagerly (`SQLSpecPlugin(sqlspec, app)`) or via factory (`plugin = SQLSpecPlugin(sqlspec); plugin.init_app(app)`).

```python
from typing import Annotated, Any
from fastapi import Depends, FastAPI
from sqlspec import SQLSpec
from sqlspec.adapters.asyncpg import AsyncpgConfig, AsyncpgDriver
from sqlspec.extensions.fastapi import SQLSpecPlugin

sqlspec = SQLSpec()
sqlspec.add_config(
    AsyncpgConfig(
        connection_config={"dsn": "postgresql://app:app@localhost:5432/orders"},
        extension_config={"fastapi": {"commit_mode": "autocommit", "session_key": "db_session"}},
    )
)
app = FastAPI()
db_plugin = SQLSpecPlugin(sqlspec, app)
SessionDep = Annotated[AsyncpgDriver, Depends(db_plugin.provide_session())]


@app.get("/orders")
async def list_orders(db: SessionDep) -> dict[str, Any]:
    return {"orders": await db.select("SELECT id, status, amount FROM orders")}
```

- `init_app()` wraps `app.router.lifespan_context` and mounts `SQLSpecTransactionMiddleware` (lazy checkout, see [commit-modes.md](commit-modes.md)), plus optional `CorrelationMiddleware` and `SQLCommenterMiddleware`.
- Middleware order: `app.add_middleware(...)` prepends. Register custom middleware *before* constructing `SQLSpecPlugin` if it needs `request.state.db_connection`.

## Config Keys (`extension_config["fastapi"]`)

| Key | Default | Purpose |
| --- | --- | --- |
| `connection_key` / `session_key` / `pool_key` | `"db_connection"` / `"db_session"` / `"db_pool"` | Request/app state slots; must be unique per config |
| `commit_mode` | `"autocommit"` | `"autocommit"`, `"autocommit_include_redirect"`, `"manual"` (required for BigQuery) |
| `extra_commit_statuses` / `extra_rollback_statuses` | `None` | `set[int]` overrides |
| `disable_di` | `False` | Skip middleware registration |
| `enable_correlation_middleware` / `correlation_header` | `True` / `"x-request-id"` | Correlation extraction (`correlation_headers`, `auto_trace_headers=True`) |
| `enable_sqlcommenter_middleware` / `sqlcommenter_framework` | `True` / `"fastapi"` | Needs `statement_config.enable_sqlcommenter=True` |
| `tenant_extractor` | `None` | Request tenant extractor for `SQLSpecTenantMiddleware` |
| `replica_*_key` / `enable_routing_middleware` / `default_routing_mode` | `"db_replica_*"` / `True` / `"auto"` | Replica routing and primary pinning (`primary_pin_cookie`, `primary_pin_secret`, `routing_header`) |
| `pagination_cursor_secret` / `_ttl` / `_encrypted` | `None` / `None` / `False` | Defaults for cursor filter deps |

## Session & Connection Injection

- `provide_session(key=None)` — cache at module scope (`SessionDep = Annotated[...]`) so FastAPI deduplicates the callable. Also accepts a config instance or class for type-checker narrowing.
- `provide_async_session(key=None)` / `provide_sync_session(key=None)` — narrowed return types.
- `provide_replica_session(key=None)` / `provide_routing_session(key=None)` — replica/primary routing.
- `provide_connection(key=None)` — raw driver connection (shares the middleware-owned transaction).

```python
from fastapi import HTTPException


@app.get("/orders/{order_id}")
async def get_order(order_id: int, db: SessionDep) -> dict[str, Any]:
    rows = await db.select("SELECT * FROM orders WHERE id = $1", order_id)
    if not rows:
        raise HTTPException(status_code=404, detail="order not found")
    return {"order": rows[0]}
```

Raising `HTTPException(404)` rolls back under `autocommit`.

## Filter Dependencies (`provide_filters`)

Define `provide_filters(FilterConfig(...))` at module scope so FastAPI emits query params in OpenAPI and reuses the memoized callable:

```python
from uuid import UUID
from sqlspec import sql
from sqlspec.core import FilterTypes
from sqlspec.extensions.fastapi import FilterConfig

order_filters = db_plugin.provide_filters(
    FilterConfig(
        id_filter=UUID,
        search="customer_name,notes",
        search_ignore_case=True,
        pagination_type="limit_offset",
        pagination_size=25,
        sort_field="created_at",
        sort_order="desc",
        created_at=True,
    )
)
FiltersDep = Annotated[list[FilterTypes], Depends(order_filters)]


@app.get("/orders/search")
async def search_orders(db: SessionDep, filters: FiltersDep) -> dict[str, Any]:
    stmt = sql.select("*").from_("orders")
    for flt in filters:
        stmt = flt.append_to_statement(stmt)
    return {"orders": await db.select(stmt)}
```

| `FilterConfig` key | Query param(s) |
| --- | --- |
| `id_filter=UUID` | `?ids=<uuid>` |
| `created_at=True` / `updated_at=True` | `?createdBefore=&createdAfter=` / `?updatedBefore=&updatedAfter=` |
| `pagination_type="limit_offset"` | `?currentPage=&pageSize=` (capped by `pagination_max_size`, default `1000`) |
| `pagination_type="cursor"` | `?cursor=&pageSize=` |
| `search="col1,col2"` | `?searchString=&searchIgnoreCase=` |
| `sort_field="created_at"` | `?orderBy=&sortOrder=` (`sort_field_aliases`, `sort_field_camelize`) |
| `in_fields` / `not_in_fields` | `?<field>In=` / `?<field>NotIn=` |
| `null_fields` / `not_null_fields` | `?<field>IsNull=` / `?<field>IsNotNull=` |
| `boolean_fields` / `choice_fields` | `?<field>=` (`ChoiceField` from `sqlspec.extensions.fastapi.providers`) |

## Multi-Bind & Migrations

Give each config unique `connection_key` / `session_key` / `pool_key` (duplicates raise `ImproperConfigurationError`), then pass the key to `provide_session("primary_session")`. See [multi-database.md](multi-database.md).

Run the standalone CLI against your registry (`SQLSPEC_APP=package.module:sqlspec`):

```bash
uv run sqlspec upgrade
uv run sqlspec show-current-revision
```

See [migrations.md](migrations.md) and [filters.md](filters.md).
