---
name: sqlspec
description: "Type-safe SQL query mapper for Python with 27 adapters, builder, SQLFileLoader, Arrow, migrations, and plugins. Use when writing sqlspec queries, filters, or services. Don't use for SQLAlchemy ORM."
license: MIT
user-invocable: false
disable-slash-command: true
---

# SQLSpec

Type-safe SQL query mapper for Python (not an ORM): raw SQL, `sql.*` builder, and `SQLFileLoader` files run through a sqlglot AST pipeline for validation, parameter rebinding, and dialect conversion.

## Rules

- Import typed adapters from `sqlspec.adapters.<name>` (`AsyncpgConfig`, `SqliteConfig`, `DuckDBConfig`, etc.), never generic base classes.
- Always scope sessions via `provide_session(config)` or config-backed `SQLSpecAsyncService` / `SQLSpecSyncService`. Never hold a pooled connection across slow I/O or query inside an active `except:` block.
- Never add `from __future__ import annotations` in adapter/driver config modules (runtime-introspected); consumer services, handlers, and tests may use it.
- Bind regular params positionally (`await db.select("... WHERE id = $1", user_id)`), not `[user_id]`; reserve lists/tuples for `execute_many()` and `load_from_records()`.
- Match placeholders to adapter: `$1` (`asyncpg`, `psqlpy`), `%s` (`psycopg`, `asyncmy`, `pg8000` exec), `?` (`sqlite`, `duckdb`, `db2`, `pydrda`, `mssql_python`, `databricks`), `:name` (`oracledb`, `databricks` named), `@name` (`bigquery`, `spanner`).
- In `sql.merge()` / `on_conflict().do_update()`, use `sql.col("col", "src")` / `sql.c.col` for column refs and `sql.var(...)` / `sql.raw("NOW()")` for SQL tokens; strings bind as literals.
- Wrap joined queries with overlapping columns in a derived subquery (`sql.select("*").from_(joined, alias="base")`) before applying `SearchFilter`, `OrderByFilter`, or `create_filter_dependencies()`.
- Set `native_only=True` on `select_stream()` / `select_to_arrow()` when fallback hides a memory or perf bug; check `config.storage_capabilities()` before generic bulk ingest.
- On `ArrowResult(return_format="reader")`, calling `get_data()` hands out the live stream (row helpers then raise `ValueError`); calling a row helper first caches rows so `get_data()` returns a fresh reader.
- `PsycopgAsyncConfig` defaults `autocommit=False` outside middleware (commit, use `transaction()`, or set `autocommit=True` on standalone writes) and rejects `enable_alloydb=True` (sync-only).
- On `AsyncpgConfig` with `enable_json_codecs=True`, pass `dict`/`list` or raw JSON `bytes` for `JSONB`, not pre-dumped JSON strings.
- BigQuery requires `commit_mode="manual"`.
- `driver.to_schema()` defaults `normalize_nested=True`; `sqlspec.utils.schema.to_schema()` defaults `normalize_nested=False`.
- Dishka-first Litestar apps disabling SQLSpec DI set `extension_config={"litestar": {"disable_di": True, "manage_lifespan": True}}` so pool shutdown still runs.
- `sqlspec.extensions.adk` is deprecated (`DeprecationWarning` in `0.77+`, retained in `0.78.0`); use `google-adk`'s built-in session, memory, and artifact services for new work.
- Use `advanced-alchemy` (not `sqlspec`) for SQLAlchemy ORM repositories and Alembic. For Litestar DI/routing conventions, refer to `litestar`.

## Minimal Example

```python
from dataclasses import dataclass
from sqlspec import SQLSpec
from sqlspec.adapters.asyncpg import AsyncpgConfig
from sqlspec.core.filters import LimitOffsetFilter, OrderByFilter


@dataclass
class User:
    id: int
    name: str
    email: str


config = AsyncpgConfig(
    connection_config={"dsn": "postgresql://user:pass@localhost:5432/mydb", "min_size": 2, "max_size": 10},
)
db_manager = SQLSpec()
db_manager.add_config(config)


async def list_active_users(page: int = 1, page_size: int = 25) -> list[User]:
    filters = [
        OrderByFilter(field_name="name", sort_order="asc"),
        LimitOffsetFilter(limit=page_size, offset=(page - 1) * page_size),
    ]
    async with db_manager.provide_session(config) as db:
        return await db.select(
            "SELECT id, name, email FROM users WHERE active = $1",
            True,
            *filters,
            schema_type=User,
        )
```

## References

| When you need to... | Read |
| --- | --- |
| Pick among 27 adapters, styles, flags, or quirks | [adapters.md](references/adapters.md) |
| Call driver query, DML, stream, or savepoint methods | [driver_api.md](references/driver_api.md) |
| Build queries, CTEs, `merge`/`upsert`, DDL, or windows | [query_builder.md](references/query_builder.md) |
| Use filters, offset/cursor pagination, or `FilterConfig` | [filters.md](references/filters.md) |
| Load `.sql` files, fragments, slots, or JSON coercion | [loader.md](references/loader.md) |
| Export/import Arrow results and `reader` semantics | [arrow.md](references/arrow.md) |
| Run `load_from_*`, `select_to_storage`, or adapter gates | [bulk-ingest.md](references/bulk-ingest.md) |
| Wire Litestar plugin (2.23+/3.0), EXPLAIN, error handlers | [extensions.md](references/extensions.md) |
| Configure commit modes or status-code overrides | [commit-modes.md](references/commit-modes.md) |
| Wire FastAPI `Depends` sessions or `provide_filters()` | [fastapi-integration.md](references/fastapi-integration.md) |
| Wire Flask `init_app()`, `get_session()`, or async portal | [flask-integration.md](references/flask-integration.md) |
| Wire Starlette lifespan, middleware, or tenant isolation | [starlette-integration.md](references/starlette-integration.md) |
| Configure multiple DBs, bind keys, or lazy settings | [multi-database.md](references/multi-database.md) |
| Wire Dishka providers or config-backed services | [dishka-integration.md](references/dishka-integration.md) |
| Structure `SQLSpecAsyncService` / `SQLSpecSyncService` | [service-patterns.md](references/service-patterns.md) |
| Use fixtures, `to_schema`, hydrators, or ID helpers | [patterns.md](references/patterns.md) |
| Run migrations, `verify`, `fix`, `squash`, `dump-schema` | [migrations.md](references/migrations.md) |
| Use `StorageRegistry`, relative keys, or `delete_many_*` | [storage.md](references/storage.md) |
| Use `AsyncEventChannel`, queues, or `SQLSpecChannelsBackend` | [events.md](references/events.md) |
| Introspect schemas, DDL order, or `ensure_schema_async` | [data-dictionary.md](references/data-dictionary.md) |
| Configure logging, correlation, OTel, Prometheus, comments | [observability.md](references/observability.md) |
| Tune concurrency, `SQLSPEC_LOOP`, BQ, or Spanner controls | [performance.md](references/performance.md) |
| Inspect caches, `StatementCacheHolder`, or AST sharing | [architecture.md](references/architecture.md) |
| Build Oracle/pgvector/Spanner vector similarity search | [vector-search.md](references/vector-search.md) |
| Follow mypyc, PEP 562 barrels, guards, and test rules | [standards.md](references/standards.md) |
| Manipulate sqlglot v30+ ASTs with `copy=False` | [sqlglot.md](references/sqlglot.md) |
| Maintain deprecated `sqlspec.extensions.adk` deployments | [adk.md](references/adk.md) |
