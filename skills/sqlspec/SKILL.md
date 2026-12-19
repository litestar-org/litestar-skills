---
name: sqlspec
description: "Use when working with sqlspec, SQLSpec, SQLFileLoader, drivers, query builders, named SQL, filters, pagination, read replicas, tenant isolation, Arrow, framework extensions, ADK stores, or observers. Not for ORM repositories — use advanced-alchemy."
---

# SQLSpec Skill

SQLSpec (`0.76.2`) is a **type-safe SQL query mapper for Python** -- NOT an ORM. Write raw SQL, use the builder API, or load SQL from files; statements pass through a sqlglot-powered AST pipeline for validation, parameter binding, and dialect conversion.

## Match-Your-Framework — read first

If your project uses one of these frameworks, **jump to its guide and skip the others**:

- **Litestar** — register configs on `SQLSpec` and pass to `SQLSpecPlugin` for DI, `litestar db` CLI, and observability. See [`references/extensions.md`](references/extensions.md).
- **FastAPI** → [`references/fastapi-integration.md`](references/fastapi-integration.md) — `Depends(plugin.provide_session())`, `Annotated[...]` handlers, filter providers.
- **Flask** → [`references/flask-integration.md`](references/flask-integration.md) — `plugin.init_app(app)`, pull-based `plugin.get_session()`, async-via-portal.
- **Starlette** → [`references/starlette-integration.md`](references/starlette-integration.md) — `request.state` sessions, lifespan wrapping, middleware.
- **Sanic** — first-party ASGI-style extension; match Sanic's app/request lifecycle.

Shared middleware semantics live in [`references/commit-modes.md`](references/commit-modes.md) and [`references/multi-database.md`](references/multi-database.md).

## Code Style Rules

- **No `from __future__ import annotations` in adapter/driver config modules** (introspected at runtime). Consumer application modules (handlers, services, tests) MAY use it.

## Quick Reference

### Adapter Pattern

```python
from sqlspec import SQLSpec
from sqlspec.adapters.asyncpg import AsyncpgConfig

config = AsyncpgConfig(
    connection_config={"dsn": "postgresql://user:pass@localhost:5432/mydb", "min_size": 2, "max_size": 10},
)
db_manager = SQLSpec()
db_manager.add_config(config)

async with db_manager.provide_session(config) as db:
    users = await db.select("SELECT * FROM users WHERE active = $1", True, schema_type=User)
```

### Query Builder Essentials

```python
from sqlspec import sql

stmt = (
    sql.select("id", "name", "email")
    .from_("users")
    .where_eq("status", "active")
    .where("created_at > :since", since=cutoff_date)
    .order_by("created_at", "desc", "id", "asc")
    .limit(50)
    .to_statement()
)

merge_stmt = (
    sql.merge("inventory", dialect="postgres")
    .using("updates")
    .on("inventory.product_id = updates.product_id")
    .when_matched_then_update(qty=sql.col("qty", "updates"))
    .when_not_matched_then_insert(product_id=sql.col("product_id", "updates"), qty=sql.col("qty", "updates"))
    .to_statement()
)
```

### Core Driver Methods

| Method | Returns | Use Case |
| --- | --- | --- |
| `select()` / `fetch()` | `list[T]` | Multi-row queries with `schema_type` mapping |
| `select_one()` / `select_one_or_none()` | `T` / `T \| None` | Single-row lookup (`NotFoundError` or `None`) |
| `select_value()` / `select_with_total()` | Scalar / `(rows, total)` | Aggregates and paginated totals |
| `select_stream()` / `select_to_arrow()` | `RowStream` / `ArrowResult` | Chunked row streaming or Arrow analytics |
| `execute()` / `execute_many()` / `transaction()` | `SQLResult` / context | DML execution, batches, and atomic scopes |

Full 17-method matrix (`select_to_storage()`, `execute_stack()`, `load_from_*()`, savepoints) in [Driver Method Reference](references/driver_api.md).

### Arrow Integration Basics

```python
arrow_result = await db.select_to_arrow(
    "SELECT * FROM large_dataset WHERE region = $1",
    region,
    return_format="reader",
    batch_size=10_000,
)
await db.load_from_arrow("users", arrow_result)
await db.load_from_records("users", [{"id": 1, "name": "Ada"}])
```

<workflow>

## Workflow

### Step 1: Choose Adapter and Pattern

| Need | Adapter / API | Key Feature |
| --- | --- | --- |
| PostgreSQL | `asyncpg`, `psycopg`, `psqlpy`, `pg8000` | Async/sync (`pg8000` pure-Python sync with Cloud SQL/AlloyDB connectors), `$1`/`%s` params, auto-probed `pgvector` / `pg_textsearch` / `paradedb` |
| SQLite / DuckDB | `sqlite`, `aiosqlite`, `duckdb` | QMARK `?`, local dev, DuckDB Arrow OLAP and `ARROW_MIN_ROWS=64` contract |
| MySQL / MariaDB | `asyncmy`, `aiomysql`, `pymysql`, `mysqlconnector` | PYFORMAT `%s` (or `?`->`%s`), async/sync |
| Oracle / IBM Db2 | `oracledb`, `db2`, `pydrda` | `:name` / `?`, sync+async (`pydrda` pure-Python DRDA without `ibm_db`), `JSON_TABLE` UTF-8 4000B handling, `SYSCAT` reflection |
| SQL Server / Sybase | `mssql_python`, `pymssql`, `sybase`, `sqlanywhere` | `tsql` (`DECLARE @var` preserved), `sybase`, `sqlanywhere` dialects |
| Cloud / Analytics | `bigquery`, `spanner`, `snowflake`, `databricks`, `teradata`, `adbc`, `arrow_odbc` | `@name` / `%s` / `?` / `:name`, Spanner Property Graph/Vector, Databricks Unity Catalog & Volumes Parquet staging, Snowflake & Teradata ADK, Arrow-first ETL |
| Routing & Tenancy | `ReplicaGroup`, `TenantContext`, `SQLSpecTenantMiddleware` | Read/write splitting, primary pinning, RLS/session-var isolation |
| Queries & Files | `sql.*`, `SQLFileLoader` | Builder AST, `-- param:`, `-- fragment:`, `/* include: */`, `/* slot: */` |
| Bulk Ingest / Export | `load_from_*()`, `select_to_storage()` | Check adapter matrix before picking native Arrow/storage paths |

### Step 2: Implement

1. Configure the typed adapter (`connection_config` normalizes `dsn`/`url`/`conninfo`, `database`/`dbname`, `user`/`username`).
2. Register via `SQLSpec.add_config()` and scope connections with `provide_session()` or config-backed `SQLSpecAsyncService`.
3. Pass `schema_type=` (msgspec Struct, dataclass, or Pydantic) and apply `LimitOffsetFilter`, `CursorFilter`, `OrderByFilter`, `SearchFilter`, `BeforeAfterFilter`, or `InCollectionFilter`.
4. Use `select_stream(..., native_only=True)` when bounded-memory streaming is mandatory, and verify native capabilities before calling `load_from_arrow()` / `load_from_storage()`.

### Step 3: Validate

Verify the checklist below before finishing.

</workflow>

<guardrails>

## Guardrails

- **Import specific typed adapters** (`sqlspec.adapters.<name>`), never generic base classes; pass `schema_type` for typed row mapping.
- **Always use context managers** (`provide_session()` or config-backed `SQLSpecAsyncService`); never hold connections outside them or query inside active `except:` blocks.
- **Bind regular parameters as positional arguments**: `await db.select("... WHERE id = $1", user_id)` — not `[user_id]`. Never concatenate SQL strings; use the builder, `-- param:` / `/* slot: */` directives, or `SQLFileLoader`.
- **Match parameter style to adapter**: `$1` (`asyncpg`/`psqlpy`), `%s` (`psycopg`/`asyncmy`/`pg8000` execution), `?` (`sqlite`/`duckdb`/`db2`/`pydrda`/`mssql_python`/`databricks` default), `:name` (`oracledb`/`databricks` with `paramstyle="named"`), `@name` (`bigquery`/`spanner`).
- **Query builder expressions**: in `merge()` / `on_conflict().do_update()`, pass column references via `sql.col("col", "src")` / `sql.c.col` and SQL functions/tokens via `sql.raw("NOW()")` or `sql.var(...)` because strings bind as literals.
- **Psycopg & AsyncPG gotchas**: `PsycopgAsyncConfig` defaults `autocommit=False` outside framework middleware (commit or use `transaction()` on standalone writes) and rejects `enable_alloydb=True`; on `AsyncpgConfig` with `enable_json_codecs=True`, pass Python dicts/lists or raw `bytes` (not pre-dumped JSON strings) for `JSONB`.
- **BigQuery & `to_schema` defaults**: BigQuery requires `commit_mode="manual"`; `driver.to_schema()` defaults `normalize_nested=True` while `sqlspec.utils.schema.to_schema()` defaults `normalize_nested=False`.
- **`native_only=True` & `return_format="reader"`**: set `native_only=True` when eager fallback would hide a bug. On single-pass `ArrowResult` readers, calling `get_data()` (or `write_to_storage_*()`) hands out the live stream so subsequent row helpers raise `ValueError`; calling a row helper first materializes rows so `get_data()` returns a fresh `RecordBatchReader`.

</guardrails>

<validation>

### Validation Checkpoint

- [ ] Typed adapter imported from `sqlspec.adapters.<name>` with matching parameter style and context-managed lifecycle
- [ ] Queries use `schema_type`, builder expressions (`sql.col()` / `sql.raw()`), or validated `SQLFileLoader` slots (no string concatenation)
- [ ] Filters use SQLSpec filter objects (`LimitOffsetFilter`, `CursorFilter`, `OrderByFilter`, `SearchFilter`), wrapping joined tables in a derived subquery if column names overlap
- [ ] Dishka-first Litestar apps disabling SQLSpec DI set `extension_config={"litestar": {"disable_di": True, "manage_lifespan": True}}`
- [ ] Streaming/Arrow paths check adapter matrix (`native_only=True` where required); BigQuery uses `commit_mode="manual"` and is not used as an OLTP ADK store

</validation>

<example>

## Example

**Task:** "Set up an asyncpg adapter, define a typed model, and execute a parameterized query with pagination."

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
    active: bool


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
            "SELECT id, name, email, active FROM users WHERE active = $1",
            True,
            *filters,
            schema_type=User,
        )


async def get_user_count() -> int:
    async with db_manager.provide_session(config) as db:
        return await db.select_value("SELECT COUNT(*) FROM users WHERE active = $1", True)
```

</example>

## References Index

> **Choosing `sqlspec` vs `advanced-alchemy`:** Pick `advanced-alchemy` (`../advanced-alchemy/SKILL.md`) for an opinionated SQLAlchemy ORM service/repository layer (`UUIDAuditBase`, lifecycle hooks, Alembic). Pick `sqlspec` for explicit SQL, multi-engine adapters (PostgreSQL, Oracle, Db2, Sybase, DuckDB, BigQuery, Spanner, Snowflake, Teradata), and Arrow pipelines.

- **[Standards & Mypyc](references/standards.md)** — Type annotation rules, PEP 562 lazy barrels, and mypyc class patterns.
- **[SQLglot Best Practices](references/sqlglot.md)** — v30+ AST manipulation and `copy=False` pattern.
- **[Architecture & Caching](references/architecture.md)** — Global caches, `StatementCacheHolder`, and zero-copy AST sharing.
- **[Performance & Cloud Controls](references/performance.md)** — Bounded async bridge, BigQuery job controls, Spanner session controls.
- **[Data Dictionary](references/data-dictionary.md)** — Dialect flags, schema reflection, Spanner Property Graph, ADBC metadata.
- **[Query Builder API](references/query_builder.md)** — `sql.*` builders, `order_by` ergonomics, boolean-projection rules, Oracle `Merge`.
- **[Driver Method Reference](references/driver_api.md)** — Full 17-method matrix, streaming lifetimes, storage bridge, transactions.
- **[Filter & Pagination System](references/filters.md)** — Offset/cursor pagination, `SearchFilter`, `OrderByFilter`, Litestar/FastAPI DI.
- **[Arrow & ADBC Integration](references/arrow.md)** — `select_to_arrow()`, single-pass `reader` semantics, cross-DB pipelines.
- **[Native Bulk Ingest](references/bulk-ingest.md)** — `load_from_arrow()`, `load_from_storage()`, `load_from_records()`, adapter gates.
- **[SQL File Loading](references/loader.md)** — `SQLFileLoader`, `-- param:`, `-- fragment:`, `/* include: */`, `/* slot: */`.
- **[Adapter & Driver Registry](references/adapters.md)** — All 27 adapters, dialects, parameter styles, and connector quirks.
- **[Framework Extensions](references/extensions.md)** — Litestar plugin, FastAPI/Flask/Starlette/Sanic links, commit modes.
- **[Storage Integration](references/storage.md)** — `StorageRegistry` lifecycle, `ObStoreBackend`/`FSSpecBackend`, extension storage.
- **[Event Channels (Pub/Sub)](references/events.md)** — `AsyncEventChannel`, `notify_queue`/`aq`/`poll_queue` transports.
- **[ADK Extension](references/adk.md)** — ADK 2 session/memory/artifact stores, Spanner hybrid RRF, Snowflake/Teradata stores.
- **[Native Migration Runner](references/migrations.md)** — `sqlspec` CLI (`upgrade`, `verify`, `fix`, `squash`, `dump-schema`), content-only checksums, timestamp versioning, `ddl_migrations`, `litestar db`.
- **[Observability & Tracing](references/observability.md)** — Telemetry, logging, correlation extraction, parameter redaction.
- **[Design Patterns](references/patterns.md)** — Services, `on_conflict` expressions, multi-key JSONL/sharded fixtures, production gotchas.
- **[Service Patterns](references/service-patterns.md)** — `SQLSpecAsyncService`, named SQL templates, variadic filter wiring.
- **[Dishka Integration](references/dishka-integration.md)** — `FromDishka` providers, REQUEST-scoped driver/services, handler injection.
- **[Vector Search](references/vector-search.md)** — Oracle `VECTOR_DISTANCE`, Vertex AI embeddings, pgvector cross-reference.

## Official References

- <https://sqlspec.dev/>
- <https://sqlspec.dev/changelog/>
- <https://github.com/litestar-org/sqlspec>
- [SQLglot Docs](https://sqlglot.com/sqlglot.html) | [PyArrow Docs](https://arrow.apache.org/docs/python/)

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
