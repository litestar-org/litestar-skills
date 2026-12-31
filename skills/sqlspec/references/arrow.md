# Arrow & ADBC Integration

- [`select_to_arrow()` & Formats](#select_to_arrow--formats)
- [Single-Pass `return_format="reader"`](#single-pass-return_formatreader)
- [Native Export Paths & Relocations](#native-export-paths--relocations)
- [Row Streaming vs Arrow](#row-streaming-vs-arrow)
- [Cross-Database Arrow Pipeline](#cross-database-arrow-pipeline)
- [Type Mapping](#type-mapping)

## `select_to_arrow()` & Formats

`select_to_arrow()` / `fetch_to_arrow()` returns an `ArrowResult`, not a bare `pyarrow.Table`:

```python
arrow_result = await db_session.select_to_arrow(
    "SELECT * FROM large_dataset WHERE region = $1",
    region,
    return_format="table",
    native_only=False,
)
table = arrow_result.data
```

| `return_format` | Payload |
| --- | --- |
| `"table"` | `pyarrow.Table` |
| `"batch"` | Single `pyarrow.RecordBatch` |
| `"batches"` | Iterator of `RecordBatch` |
| `"reader"` | `pyarrow.RecordBatchReader` |

Use `batch_size=` for batch/reader sizing and `arrow_schema=` to stabilize types. Empty row-based results preserve cursor column names and `arrow_schema` field types. Set `native_only=True` when dict-to-Arrow fallback would hide a memory or performance bug.

## Single-Pass `return_format="reader"`

- Calling `get_data()`, `coerce_arrow_table()`, `coerce_arrow_batches()`, or `write_to_storage_*()` first hands out the live stream; subsequent row helpers (`len()`, `iter()`, `column_names`, `num_rows`, `num_columns`, `to_dict()`, `to_pandas()`, `to_polars()`) raise `ValueError`.
- Calling a row helper first drains the stream into `_cached_table`; repeated helper reads reuse it, and subsequent `get_data()` returns a fresh `RecordBatchReader` over the cached table.

## Native Export Paths & Relocations

- **Native export**: `adbc`, `arrow_odbc`, `duckdb`, `bigquery`, `databricks` (Cloud Fetch), `mssql_python` (bulkcopy), `pymssql` (`sys.dm_exec_describe_first_result_set` disambiguation for all-NULL `BINARY`/`NUMBER`), `oracledb`, `pg8000`, `pydrda`, `psycopg`, `cockroach_*`, `sqlite`/`aiosqlite`, `pymysql`/`aiomysql`/`mysqlconnector`, `snowflake`, `sybase`, `sqlanywhere`, `teradata`, `db2`. `asyncmy`, `asyncpg`, `psqlpy`, and `spanner` fall back to row conversion.
- `config.supports_arrow_streaming` is a capability flag (true on `adbc`, `arrow_odbc`, `bigquery`, `databricks`, `duckdb`, `mssql_python`, `oracledb`, `snowflake`), not a separate `select_arrow_stream()` method.
- **0.77.0 import relocations**: PostgreSQL COPY binary Arrow framing moved from `sqlspec.utils.arrow_helpers` to `sqlspec.driver._wire_arrow` (lazily exported on `sqlspec.driver`: `encode_arrow_batch_pg_binary`, `iter_pgcopy_binary_chunks`, `iter_pgcopy_binary_chunks_async`). Oracle DataFrame-to-Arrow helpers moved to `sqlspec.adapters.oracledb.core` (still exported on `sqlspec.adapters.oracledb`).

## Row Streaming vs Arrow

Use `select_stream(..., native_only=True)` for row-by-row bounded-memory iteration and `select_to_arrow(return_format="reader")` for columnar batch pipelines. Native row streaming and Arrow streaming are independent capability flags.

## Cross-Database Arrow Pipeline

```python
source_result = await source_session.select_to_arrow(
    "SELECT * FROM events WHERE updated_at > $1",
    last_sync,
    return_format="reader",
)
job = await target_session.load_from_arrow("events", source_result, overwrite=False)
```

Keep `ArrowResult` intact between SQLSpec sessions. Use `load_from_records()` for Python rows (normalizes through Arrow). See [bulk-ingest.md](bulk-ingest.md) for adapter gates.

## Type Mapping

| SQL | Arrow |
| --- | --- |
| `INTEGER` / `BIGINT` | `int64` |
| `REAL` / `DOUBLE` | `float64` |
| `VARCHAR` / `TEXT` | `utf8` |
| `BOOLEAN` | `bool_` |
| `DATE` / `TIMESTAMP` | `date32` / `timestamp[us]` |
| `DECIMAL` | `decimal128` |
| `BLOB` / `BYTEA` | `binary` |
| `JSON` / `JSONB` | serialized string or native JSON |
| `UUID` | string unless native schema preserves UUID |
