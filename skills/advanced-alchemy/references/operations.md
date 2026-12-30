# Operations, Listeners, and Serialization

- [`OnConflictUpsert` and Bulk Builders](#onconflictupsert-and-bulk-builders)
- [`MergeStatement` (`1.13+` Hardening)](#mergestatement-113-hardening)
- [`resolve_upsert_strategy` and Helpers](#resolve_upsert_strategy-and-helpers)
- [Session Listeners and OpenTelemetry](#session-listeners-and-opentelemetry)
- [JSON Serialization](#json-serialization)

`advanced_alchemy.operations` exports `MergeStatement`, `OnConflictUpsert`, `UpsertKind`, `UpsertStrategy`, `resolve_column_default`, `resolve_upsert_strategy`, and `validate_identifier`. Repositories and Litestar stores call these under the hood for `upsert()` / `upsert_many()`.

## `OnConflictUpsert` and Bulk Builders

`OnConflictUpsert.supports_native_upsert(dialect_name)` returns `True` for `postgresql`, `sqlite`, `duckdb`, `cockroachdb`, `mysql`, and `mariadb`, and `False` for `oracle`, `mssql`, and `spanner+spanner`.

```python
from advanced_alchemy.operations import OnConflictUpsert
from sqlalchemy.ext.asyncio import AsyncSession


async def upsert_order(session: AsyncSession, order_table, values: dict) -> None:
    dialect_name = session.bind.dialect.name
    stmt = OnConflictUpsert.create_upsert(
        table=order_table,
        values=values,
        conflict_columns=["external_id"],
        update_columns=["status", "total"],
        dialect_name=dialect_name,
    )
    await session.execute(stmt)
```

Bulk statement builders:

- `create_upsert_many(table, rows, conflict_columns, update_columns=None, dialect_name=None, validate_identifiers=False, model_type=None) -> Insert`: Multi-row `ON CONFLICT DO UPDATE` (PostgreSQL, SQLite, DuckDB, CockroachDB) or `ON DUPLICATE KEY UPDATE` (MySQL, MariaDB). Automatically bumps `updated_at` when `model_type` defines it and it is absent from `update_columns` / `conflict_columns`.
- `create_merge_many(table, rows, conflict_columns, update_columns=None, dialect_name=None, validate_identifiers=False) -> MergeStatement`: Multi-row `MERGE` for `oracle`, `postgresql` (15+), and `mssql`. Populates missing PK/column defaults via `resolve_column_default`.
- `create_insert_or_update_many(table, rows) -> Insert`: Google Cloud Spanner `INSERT OR UPDATE` (`dml_strategy="insert_or_update"`, supports `.returning(model_type)` on PK matches).

## `MergeStatement` (`1.13+` Hardening)

Compiles dialect-specific `MERGE INTO ... USING ...`:

- **Oracle**: `SELECT ... FROM DUAL` (or `UNION ALL` for `create_merge_many`).
- **PostgreSQL 15+**: `USING (VALUES (...)) AS src(...)`.
- **MSSQL**: `USING (VALUES (...)) AS src(...)` with trailing semicolon (`;`).
- **CockroachDB (`1.13+`)**: `create_merge_upsert` and `create_merge_many` raise `NotImplementedError` — use `create_upsert` / `create_upsert_many` instead.

Single-row `create_merge_upsert(...)` returns `(MergeStatement, additional_params)`. Always merge `additional_params` (e.g. generated UUID PKs) into the bind dict passed to `session.execute`:

```python
from advanced_alchemy.operations import OnConflictUpsert

merge_stmt, extra_params = OnConflictUpsert.create_merge_upsert(
    table=order_table,
    values={"external_id": "ord-42", "status": "paid", "total": 99},
    conflict_columns=["external_id"],
    update_columns=["status", "total"],
    dialect_name="oracle",
)
await session.execute(merge_stmt, {**extra_params, "external_id": "ord-42", "status": "paid", "total": 99})
```

In `1.13+`, `MergeStatement` sets `is_dml = True`, `inherit_cache = False`, and inherits SQLAlchemy `Generative`, so `.execution_options(...)` clones cleanly and `RoutingSyncSession` routes it to writers.

## `resolve_upsert_strategy` and Helpers

`resolve_upsert_strategy(table, match_fields, dialect) -> UpsertStrategy(kind, supports_returning, conflict_columns, dialect_name)` returns cached `kind`:

- `"on_conflict"`: PostgreSQL, CockroachDB, SQLite, DuckDB (`supports_returning=True` when supported); MySQL/MariaDB (`supports_returning=False`, only when one unambiguous unique key matches).
- `"merge"`: Oracle and MSSQL (`supports_returning=False`).
- `"insert_or_update"`: Spanner (`supports_returning=True`, PK matches only).
- `"fallback"`: Non-unique/partial/expression `match_fields` or ambiguous MySQL/MariaDB unique keys.

`resolve_column_default(arg)` evaluates callable or literal `ColumnDefault.arg`. `validate_identifier(name)` enforces `[a-zA-Z_][a-zA-Z0-9_]*` (pass `validate_identifiers=True` for config-supplied identifiers; never interpolate untrusted user input).

## Session Listeners and OpenTelemetry

`SQLAlchemy*Config` automatically registers:

- `SyncFileObjectListener` / `AsyncFileObjectListener`: flush-time tracking, post-commit I/O, rollback cleanup.
- `SyncCacheListener` / `AsyncCacheListener` / `CacheInvalidationListener`: post-commit version bump and entity invalidation.
- `touch_updated_timestamp`: `before_flush` hook updating `updated_at` on dirty instances (`1.13+` uses `state.committed_state` and preserves explicit manual assignments).

Disable per config (`enable_touch_updated_timestamp_listener=False`, `enable_file_object_listener=False`), per session (`session.info["enable_cache_listener"] = False` / `session.info["enable_file_object_listener"] = False`), or per engine (`execution_options={...}`, honored in `1.13+`).

Engines resolve `sqlalchemy.create_engine` / `create_async_engine` at call time, so `SQLAlchemyInstrumentor().instrument()` works even after importing `advanced_alchemy`.

## JSON Serialization

`advanced_alchemy.utils.serialization` prefers `msgspec`, falls back to `orjson`, then stdlib `json`:

```python
from advanced_alchemy.utils.serialization import decode_json, encode_json

payload: str = encode_json({"id": "abc", "total": 99})
parsed: dict = decode_json(payload)
```

For round-trippable `Decimal`, `UUID`, `bytes`, `set`, and `timedelta` values, use `encode_complex_type` / `decode_complex_type`.
