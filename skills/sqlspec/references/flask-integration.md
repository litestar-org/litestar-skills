# Flask Integration

- [Install & Factory Setup](#install--factory-setup)
- [Lifecycle & Config Keys](#lifecycle--config-keys)
- [Pull-Based Sessions, `app_context()` & Blueprints](#pull-based-sessions-app_context--blueprints)
- [Filters & Async Adapters via `PortalProvider`](#filters--async-adapters-via-portalprovider)
- [Migrations / CLI](#migrations--cli)

## Install & Factory Setup

Install `sqlspec[flask,<adapter>]`. Either attach eagerly (`SQLSpecPlugin(sqlspec, app)`) or use the factory pattern (registering twice raises `ImproperConfigurationError`):

```python
from flask import Flask
from sqlspec import SQLSpec
from sqlspec.adapters.sqlite import SqliteConfig, SqliteDriver
from sqlspec.extensions.flask import SQLSpecPlugin

sqlspec = SQLSpec()
sqlspec.add_config(
    SqliteConfig(
        connection_config={"database": "app.db"},
        extension_config={"flask": {"commit_mode": "autocommit", "session_key": "db_session"}},
    )
)
plugin = SQLSpecPlugin(sqlspec)


def create_app() -> Flask:
    app = Flask(__name__)
    plugin.init_app(app)

    @app.get("/orders")
    def list_orders() -> dict[str, object]:
        db: SqliteDriver = plugin.get_session()
        return {"orders": db.select("SELECT id, status FROM orders ORDER BY id")}

    return app
```

## Lifecycle & Config Keys

`init_app(app)` validates unique `session_key` / `connection_key`, starts a `PortalProvider` daemon thread only if any config is async, creates pools under `app.extensions["sqlspec"]["pools"][session_key]` (no `pool_key` in Flask), mounts `before_request` (lazy checkout + correlation), `after_request` (commit/rollback + `X-Correlation-ID`), and `teardown_appcontext` (close/release), and registers an `atexit` shutdown hook.

| `extension_config["flask"]` key | Default | Purpose |
| --- | --- | --- |
| `session_key` | `"db_session"` | Pool slot, `get_session()` lookup, and session cache key |
| `connection_key` | `"sqlspec_connection_<session_key>"` | `flask.g` attribute for the raw connection |
| `commit_mode` | `"autocommit"` | `"autocommit"`, `"autocommit_include_redirect"`, `"manual"` (required for BigQuery) |
| `extra_commit_statuses` / `extra_rollback_statuses` | `None` | `set[int]` overrides (see [commit-modes.md](commit-modes.md)) |
| `disable_di` | `False` | Skip request hooks |
| `enable_correlation_middleware` / `correlation_header` | `True` / `"x-request-id"` | Correlation extraction (`correlation_headers`, `auto_trace_headers=True`) |
| `enable_sqlcommenter_middleware` | `True` | Needs `statement_config.enable_sqlcommenter=True` |

## Pull-Based Sessions, `app_context()` & Blueprints

- `plugin.get_session(key=None)` caches and returns the same driver per request; `plugin.get_connection(key=None)` returns the raw connection. Pass `session_key` for multi-bind (see [multi-database.md](multi-database.md)).
- Blueprints inherit hooks automatically once `plugin.init_app(app)` runs.
- Outside requests (CLIs, threads), push an application context:

```python
from flask import current_app


def backfill_orders() -> None:
    app = current_app._get_current_object()
    with app.app_context():
        db = plugin.get_session()
        db.execute("UPDATE orders SET migrated = 1 WHERE migrated IS NULL")
```

## Filters & Async Adapters via `PortalProvider`

Build filter objects manually from `flask.request.args` (see [filters.md](filters.md)):

```python
from flask import request
from sqlspec import sql
from sqlspec.core import LimitOffsetFilter, OrderByFilter, SearchFilter

page = int(request.args.get("page", 1))
page_size = int(request.args.get("page_size", 20))
filters = [
    LimitOffsetFilter(limit=page_size, offset=page_size * (page - 1)),
    OrderByFilter(field_name="created_at", sort_order=request.args.get("sort_order", "desc")),
]
if q := request.args.get("search"):
    filters.append(SearchFilter(field_name={"customer_name"}, value=q, ignore_case=True))
stmt = sql.select("*").from_("orders")
for flt in filters:
    stmt = flt.append_to_statement(stmt)
```

**Async adapters (`asyncpg`, `aiosqlite`, async `psycopg`)**: `PortalProvider` (backed by native `asyncio` in `sqlspec.utils.concurrency`, zero `anyio`) runs async configs on a background event-loop thread and bridges `db.select()` / `execute()` transparently. Prefer sync adapters when first-class sync drivers exist (no cross-thread hop). Never call `asyncio.run()` inside a Flask handler or manually close portal-owned pools outside `atexit`.

## Migrations / CLI

Run the standalone CLI with `SQLSPEC_APP=package.module:sqlspec` (`uv run sqlspec upgrade`). See [migrations.md](migrations.md).
