# Driver Method Reference

- [Method Matrix](#method-matrix)
- [Binding & Return Notes](#binding--return-notes)
- [Row Streaming Lifetimes](#row-streaming-lifetimes)
- [`execute_stack()` & Storage Bridge](#execute_stack--storage-bridge)
- [Transactions & Savepoints](#transactions--savepoints)

Async adapters extend `AsyncDriverAdapterBase` (`await`); sync adapters extend `SyncDriverAdapterBase`. Bind regular query parameters as variadic positional arguments (`db.select("... WHERE id = $1", user_id)`), not `[user_id]`.

## Method Matrix

| Method | Returns | Behavior / Notes |
| --- | --- | --- |
| `select()` / `fetch()` | `list[T]` / `list[dict]` | Multi-row query; `schema_type` supports msgspec, dataclass, Pydantic, attrs, TypedDict |
| `select_one()` / `fetch_one()` | `T` / `dict` | No row -> `NotFoundError`; multiple rows -> `ValueError` |
| `select_one_or_none()` / `fetch_one_or_none()` | `T \| dict \| None` | Multiple rows -> `MultipleResultsFoundError` |
| `select_value()` / `fetch_value()` | Scalar | Optional `value_type=` coercion |
| `select_value_or_none()` / `fetch_value_or_none()` | Scalar \| `None` | Optional scalar |
| `select_with_total()` / `fetch_with_total()` | `tuple[list[T], int]` | Paginated rows + total (`count_with_window=True` where supported) |
| `select_stream()` / `fetch_stream()` | `AsyncRowStream` / `SyncRowStream` | Context-managed chunk stream (`chunk_size=`, `native_only=True`) |
| `select_to_arrow()` / `fetch_to_arrow()` | `ArrowResult` | `return_format="table"\|"batch"\|"batches"\|"reader"`, `batch_size=`, `arrow_schema=`, `native_only=` |
| `select_to_storage()` | `StorageBridgeJob` | Export to local path, alias, or cloud URI (`destination=`, `format_hint=`) |
| `execute()` | `SQLResult` | Check `rows_affected`, `last_inserted_id`, `metadata` |
| `execute_many()` | `SQLResult` | Tuple/list rows for positional styles, mappings for named; `0.78.0` forwards `declared_parameters` and validates every mapping row |
| `execute_script()` | `SQLResult` | Multi-statement script |
| `execute_stack()` | `tuple[StackResult, ...]` | Execute immutable `StatementStack` |
| `load_from_arrow()` | `StorageBridgeJob` | Native Arrow ingest where supported (`overwrite=False`) |
| `load_from_storage()` | `StorageBridgeJob` | Load staged file/cloud URI (`file_format=`, `overwrite=False`) |
| `load_from_records()` | `StorageBridgeJob` | Mappings or positional rows (+ `columns=`); normalized via Arrow |
| `transaction()` | Context manager | Commits on clean exit, rolls back on exception |
| `create_savepoint()` / `release_savepoint()` / `rollback_to_savepoint()` | `SQLResult` | Savepoints inside an open transaction (`supports_savepoints`) |

## Binding & Return Notes

```python
user = await db.select_one("SELECT * FROM users WHERE id = $1", user_id, schema_type=User)
count = await db.select_value("SELECT COUNT(*) FROM users WHERE active = $1", True, value_type=int)
users, total = await db.select_with_total(
    "SELECT * FROM users WHERE active = $1 ORDER BY name LIMIT $2 OFFSET $3",
    True,
    20,
    40,
    schema_type=User,
)
result = await db.execute_many("INSERT INTO users (name, email) VALUES ($1, $2)", [("Ada", "a@x"), ("Lin", "l@x")])
```

## Row Streaming Lifetimes

```python
async with db.select_stream("SELECT id, payload FROM events ORDER BY id", chunk_size=1_000, native_only=True) as stream:
    async for row in stream:
        await process(row)
```

- Native streaming mechanisms: server-side cursors (`psycopg`, `cockroach_psycopg`, `psqlpy`, `pymssql`), transaction-owned cursors (`asyncpg`, `cockroach_asyncpg`), `SSCursor` (`pymysql`, `aiomysql`, `asyncmy`), unbuffered cursors (`mysqlconnector`), chunked `fetchmany()` (`sqlite`, `aiosqlite`, `oracledb`, `db2`, `pydrda`, `pg8000`, `mssql_python`), paged results (`bigquery`), Arrow batch readers (`adbc`, `arrow_odbc`).
- Eager fallback only: `databricks`, `duckdb`, `snowflake`, `spanner`.
- Close or exhaust the stream before running another statement on the same connection.
- On PostgreSQL drivers, roll back before reusing a connection if iteration raises.
- MySQL unbuffered cursors drain remaining rows if closed mid-iteration.
- Oracle defaults `fetch_lobs=False` (`str`/`bytes`); pass `fetch_lobs=True` only for native LOB locators.

## `execute_stack()` & Storage Bridge

```python
from sqlspec import StatementStack

stack = (
    StatementStack()
    .push_execute("INSERT INTO users (name) VALUES ($1)", "Alice")
    .push_execute_many("INSERT INTO tags (tag) VALUES ($1)", [("dev",), ("ops",)])
)
results = await db.execute_stack(stack)
job = await db.select_to_storage(
    "SELECT id, total FROM orders WHERE status = $1",
    "completed",
    destination="gs://bucket/exports/orders.parquet",
    format_hint="parquet",
)
```

Empty `load_from_records()`, mismatched mapping keys, or wrong positional widths raise `ImproperConfigurationError`. See [arrow.md](arrow.md) and [bulk-ingest.md](bulk-ingest.md).

## Transactions & Savepoints

```python
async with db.transaction():
    await db.execute("UPDATE accounts SET balance = balance - $1 WHERE id = $2", 100, from_id)
    await db.create_savepoint("sp_audit")
    try:
        await db.execute("INSERT INTO audit_events (msg) VALUES ($1)", "transfer")
        await db.release_savepoint("sp_audit")
    except RuntimeError:
        await db.rollback_to_savepoint("sp_audit")
```

Use manual `begin()` / `commit()` / `rollback()` only when a context manager cannot span the boundary.
