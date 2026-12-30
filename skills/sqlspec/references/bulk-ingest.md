# Native Bulk Ingest

Four storage bridge methods return `StorageBridgeJob` (inspect `job.telemetry["rows_processed"]`, `bytes_processed`, and `extra`):

- `load_from_arrow(table, source, *, overwrite=False)`
- `load_from_storage(table, source, *, file_format, overwrite=False)`
- `load_from_records(table, records, *, columns=None, overwrite=False)`
- `select_to_storage(statement, *parameters, destination, format_hint=None, **kwargs)`

## `load_from_records()`

```python
await driver.load_from_records("orders", [{"id": 1, "total": 9.99}, {"id": 2, "total": 4.50}])
await driver.load_from_records("orders", [(3, 1.0), (4, 2.0)], columns=["id", "total"])
```

Mappings infer columns from keys; positional rows require `columns=`. Empty records, mismatched keys, or wrong row widths raise `ImproperConfigurationError`.

## Adapter Matrix

| Adapter | Native path | Gate / caveat |
| --- | --- | --- |
| `asyncpg` | `COPY` (`copy_records_to_table` / `copy_from_query`) | Always on; atomic, exact row count |
| `psycopg` | `COPY` streaming `write_row` | Always on; atomic, exact row count |
| `cockroach_*` | PG `COPY`; opt-in `EXPORT INTO` / `IMPORT INTO` | `enable_export_into=True` / `enable_import_into=True` |
| `psqlpy` | Binary `COPY` with `INSERT` fallback | Always on |
| `adbc` | `adbc_ingest` | DuckDB chunks at 2,048 rows; Flight SQL may fall back per row |
| `duckdb` | Arrow registration + `INSERT ... SELECT`; direct cloud `COPY`/`read_*` | Needs DuckDB secrets for `s3://`/`gs://`/`r2://`, else `SyncStoragePipeline` |
| `sqlite` / `aiosqlite` | Chunked `executemany` (`batch_size=10000`) in `BEGIN IMMEDIATE` | Atomic when driver owns tx |
| `oracledb` | Direct path load in Thin mode; `executemany` fallback | `enable_direct_path_load=False` disables |
| MySQL family | `executemany`; opt-in `LOAD DATA LOCAL INFILE` | Needs server + connection + feature gate |
| `bigquery` | Parquet load / `EXPORT DATA`; optional Storage Write API | `gs://` staging; `enable_storage_write_api`, `storage_write_stream_type="PENDING"\|"COMMITTED"` |
| `spanner` | `insert_or_update` mutations; optional Batch Write API | `enable_batch_write_api`; groups commit independently |
| `mssql_python` | `cursor.bulkcopy()` | `batch_size`, `timeout`, `table_lock`, `keep_identity`, `keep_nulls`, `column_mappings` |
| `databricks` | Unity Catalog Volumes Parquet staging (`PUT`/`COPY`/`REMOVE`) | `enable_volume_staging=True`, `staging_volume_path="/Volumes/..."`, `stage_parquet_threshold_rows=1000` |
| `pg8000` / `pydrda` | Export only (`supports_native_arrow_import=False`) | `pg8000` supports `COPY` streaming |
| `arrow_odbc` | `bulk_insert_arrow` | Driver-managed |

## Security Gates & Rules

- **MySQL `LOAD DATA LOCAL INFILE`**: `pymysql`/`aiomysql` require `connection_config={"local_infile": True}` + `driver_features={"enable_local_infile_bulk_load": True}`. `asyncmy` also requires `allow_local_infile=True`. `mysqlconnector` requires `allow_local_infile=True` (+ optional `allow_local_infile_in_path`).
- **BigQuery Storage Write API**: append-only (`"PENDING"` default commits atomically; `"COMMITTED"` streams immediately). `overwrite=True` uses Parquet `WRITE_TRUNCATE`.
- **Spanner Batch Write API**: commits mutation groups independently; treat as idempotent upsert, not a single transaction.
- Check `config.storage_capabilities()` before writing adapter-agnostic ingest code. Keep adapter gates in config, not per-call overrides.
