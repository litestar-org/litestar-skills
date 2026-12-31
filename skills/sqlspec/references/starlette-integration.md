# Starlette Integration

- [Install & Setup](#install--setup)
- [Lifespan & Middleware Order](#lifespan--middleware-order)
- [Config Keys (`extension_config["starlette"]`)](#config-keys-extension_configstarlette)
- [Session, Tenant & Replica Access](#session-tenant--replica-access)
- [Manual Filters & CLI](#manual-filters--cli)

`sqlspec.extensions.starlette` provides `SQLSpecPlugin` and `SQLSpecTransactionMiddleware` (lazy checkout, commit-mode teardown). For FastAPI DI see [fastapi-integration.md](fastapi-integration.md); for Flask WSGI see [flask-integration.md](flask-integration.md).

## Install & Setup

Install `sqlspec[starlette,<adapter>]`. Wire eagerly (`SQLSpecPlugin(sqlspec, app)`) or via factory (`plugin = SQLSpecPlugin(sqlspec); plugin.init_app(app)`):

```python
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from sqlspec import SQLSpec
from sqlspec.adapters.asyncpg import AsyncpgConfig, AsyncpgDriver
from sqlspec.extensions.starlette import SQLSpecPlugin

sqlspec = SQLSpec()
sqlspec.add_config(
    AsyncpgConfig(
        connection_config={"dsn": "postgresql://app:app@localhost:5432/orders"},
        extension_config={
            "starlette": {"commit_mode": "autocommit", "session_key": "db_session", "pool_key": "db_pool"}
        },
    )
)
db_plugin = SQLSpecPlugin(sqlspec)


async def list_orders(request: Request) -> JSONResponse:
    db: AsyncpgDriver = db_plugin.get_session(request)
    rows = await db.select("SELECT id, status, amount FROM orders WHERE status = $1 ORDER BY id", "pending")
    return JSONResponse({"orders": rows})


app = Starlette(routes=[Route("/orders", list_orders, methods=["GET"])])
db_plugin.init_app(app)
```

## Lifespan & Middleware Order

- `init_app()` wraps `app.router.lifespan_context` with `db_plugin.lifespan(app)`. As of `0.77.0`, pool creation runs inside `try` so partial startup failures close only already-opened configs.
- `SQLSpecTransactionMiddleware` checks out connections lazily on first access; see [commit-modes.md](commit-modes.md) for `autocommit`, `autocommit_include_redirect`, and `manual` (required for BigQuery).
- `Starlette.add_middleware()` prepends (last added runs outermost): runtime order is `SQLCommenterMiddleware` -> `CorrelationMiddleware` -> last-registered bind -> ... -> first-registered bind -> route handler. Register custom middleware that reads `request.state.db_connection` *before* constructing `SQLSpecPlugin`.

## Config Keys (`extension_config["starlette"]`)

| Key | Default | Purpose |
| --- | --- | --- |
| `connection_key` / `session_key` / `pool_key` | `"db_connection"` / `"db_session"` / `"db_pool"` | State slots; duplicates raise `ImproperConfigurationError` (see [multi-database.md](multi-database.md)) |
| `commit_mode` | `"autocommit"` | `"autocommit"`, `"autocommit_include_redirect"`, `"manual"` |
| `extra_commit_statuses` / `extra_rollback_statuses` | `None` | `set[int]` overrides |
| `disable_di` | `False` | Skip middleware registration |
| `enable_correlation_middleware` / `correlation_header` | `True` / `"x-request-id"` | Correlation extraction (`correlation_headers`, `auto_trace_headers=True`) |
| `enable_sqlcommenter_middleware` / `sqlcommenter_framework` | `True` / `"starlette"` | Needs `statement_config.enable_sqlcommenter=True` |

## Session, Tenant & Replica Access

- `db_plugin.get_session(request, key=None)` caches the driver at `request.state.<session_key>_instance`.
- `db_plugin.get_connection(request, key=None)` returns the raw connection at `request.state.<connection_key>`.
- Replica routing: `get_db_replica_session(request, key=None)` and `get_db_routing_session(request, key=None)`.
- Tenant isolation: `SQLSpecTenantMiddleware`, `set_request_tenant`, and `tenant_bypass`.

## Manual Filters & CLI

Build filter objects from `request.query_params` (see [filters.md](filters.md)):

```python
from sqlspec import sql
from sqlspec.core import LimitOffsetFilter, SearchFilter

page = int(request.query_params.get("page", 1))
page_size = int(request.query_params.get("page_size", 20))
filters = [LimitOffsetFilter(limit=page_size, offset=page_size * (page - 1))]
if q := request.query_params.get("search"):
    filters.append(SearchFilter(field_name={"customer_name"}, value=q))
stmt = sql.select("*").from_("orders")
for flt in filters:
    stmt = flt.append_to_statement(stmt)
rows = await db.select(stmt)
```

Run standalone migrations with `SQLSPEC_APP=package.module:sqlspec uv run sqlspec upgrade`. See [migrations.md](migrations.md).
