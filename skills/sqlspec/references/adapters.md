# Adapter & Driver Registry

- [All 27 Adapters](#all-27-adapters)
- [Capability Exceptions](#capability-exceptions)
- [Type Converter Highlights](#type-converter-highlights)
- [Connection Aliases & DSN Normalization](#connection-aliases--dsn-normalization)
- [Adapter-Specific Gotchas](#adapter-specific-gotchas)

## All 27 Adapters

| Key | Dialect | Params (in -> exec) | JSON | Async | Notes |
| --- | --- | --- | --- | --- | --- |
| `adbc` | dynamic | by driver | `helper` | No | Arrow-first, clone pool |
| `aiomysql` | `mysql` | `?` -> `%s` | `helper` | Yes | `SSCursor` |
| `aiosqlite` | `sqlite` | `?` | `helper` | Yes | Async sqlite3 |
| `arrow_odbc` | dynamic | `?` | `helper` | No | ODBC Arrow reader |
| `asyncmy` | `mysql` | `%s` | `helper` | Yes | Async MySQL |
| `asyncpg` | `postgres` | `$1` | `driver` | Yes | Fastest async PG, `COPY` |
| `bigquery` | `bigquery` | `@name` | `helper` | No | Needs `commit_mode="manual"` |
| `cockroach_asyncpg` | `postgres` | `$1` | `driver` | Yes | `40001` retry, follower reads |
| `cockroach_psycopg` | `postgres` | `%s` | `helper` | Yes | `40001` retry, FT pool tuning |
| `databricks` | `databricks` | `?` or `:name` | `helper` | No | Unity Catalog, Volumes |
| `db2` | `db2` | `?` | `helper` | Both | LUW 11.5+ (`ibm_db`) |
| `duckdb` | `duckdb` | `?` | `helper` | No | In-process OLAP, Arrow |
| `mssql_python` | `tsql` | `?` | `helper` | No | `cursor.bulkcopy()` |
| `mysqlconnector` | `mysql` | `%s` | `helper` | Both | Oracle MySQL connector |
| `oracledb` | `oracle` | `:name` | `helper` | Both | Thin/Thick, AQ/TxEventQ |
| `pg8000` | `postgres` | `$1`/`:name`/`%s` -> `%s` | `helper` | No | Pure-Python, Cloud SQL/AlloyDB |
| `psqlpy` | `postgres` | `$1` | `helper` | Yes | Rust async PG |
| `psycopg` | `postgres` | `%s` | `helper` | Both | PgBouncer, AlloyDB (sync) |
| `pydrda` | `db2` | `?` | `helper` | Both | Pure-Python DRDA, no `ibm_db` |
| `pymssql` | `tsql` | `%s` (pos exec) | `helper` | No | TDS sync SQL Server |
| `pymysql` | `mysql` | `%s` | `helper` | No | Pure-Python sync MySQL |
| `sqlanywhere` | `sqlanywhere` | `?` | `helper` | No | SAP SQL Anywhere sync |
| `snowflake` | `snowflake` | `%s` | `helper` | No | Stage Parquet, query tags |
| `spanner` | `spanner` | `@name` | `helper` | Both | GoogleSQL + `spangres` |
| `sqlite` | `sqlite` | `?` | `helper` | No | Sync sqlite3 |
| `sybase` | `sybase` | `%s` | `helper` | No | SAP Sybase ASE sync |
| `teradata` | `vantage` | `?` | `helper` | No | FastLoad/FastExport |

`driver` JSON serializes natively in the driver (`asyncpg`, `cockroach_asyncpg`); `helper` serializes in SQLSpec.

## Capability Exceptions

| Flag | Exceptions / Scope |
| --- | --- |
| `supports_native_row_streaming` | `False` only on `databricks`, `duckdb`, `snowflake`, `spanner` |
| `supports_native_arrow_export` | `False` on `asyncmy`, `asyncpg`, `psqlpy`, `spanner` (others need PyArrow) |
| `supports_native_arrow_import` | `False` on `asyncmy`, `bigquery`, `db2`, `pg8000`, `pydrda`, `spanner` |
| `supports_arrow_streaming` | `True` only on `adbc`, `arrow_odbc`, `bigquery`, `databricks`, `duckdb`, `mssql_python`, `oracledb`, `snowflake` |
| `supports_transactional_ddl` | `True` on PG, SQLite, DuckDB, Db2, PyDRDA, MSSQL; `False` elsewhere |
| `supports_transactions` | `False` on `bigquery`, `databricks` |
| Event transports | `poll_queue` on all; PG adds `notify`/`notify_queue`; Oracle adds `aq`/`txeventq` |
| Read replicas | All 27 support `ReplicaGroup`/`ReplicaSpec`, `provide_replica_session()`, `provide_routing_session()`, HMAC primary pins (`sign_primary_pin`/`verify_primary_pin`) |

Check `config.storage_capabilities()` at runtime. `AsyncpgDriverFeatures`, `PyMysqlDriverFeatures`, and `Pg8000DriverFeatures` expose `connector_retry_count=3`, `connector_retry_delay=0.5`, `connector_retry_max_delay=5.0`, and `reset_session_on_release`.

## Type Converter Highlights

| Adapter | UUID | datetime | Decimal | JSON | bytes |
| --- | --- | --- | --- | --- | --- |
| `asyncpg` | native | native | text | native `jsonb` | `bytea` |
| `psycopg` | text adapt | text adapt | numeric adapt | `jsonb` adapt | `bytea` |
| `duckdb` | string cast | native | native | string | blob |
| `sqlite` | string | ISO-8601 str | string | string | blob |
| `bigquery` | string | `TIMESTAMP` | `NUMERIC` | `JSON` | `BYTES` |
| `oracledb` | `RAW(16)` | `DATE`/`TIMESTAMP` | `NUMBER` | CLOB/`JSON` | `RAW`/`BLOB` |
| `db2` | text | native (us) | native | string | `BLOB` |

## Connection Aliases & DSN Normalization

`build_connection_config` and `sqlspec.utils.config_tools` (`normalize_connection_config`, `parse_mysql_dsn`, `parse_odbc_connection_string`) normalize:

- **PG / CockroachDB**: `dsn`/`conninfo`/`url`/`connection_string`, `database`/`dbname`/`db`, `user`/`username`.
- **SQLite / DuckDB**: `database`/`path`/`uri`/`dsn` (strips `sqlite://`/`duckdb://`).
- **MySQL**: parses `mysql://`; normalizes `user`/`username`, `password`/`passwd`, `database`/`db`.
- **Db2 (`Db2ConnectionParams`)**: maps `database`, `hostname`, `port`, `protocol`, `user`, `password`, `current_schema`, `security`, `ssl_server_certificate`, `authentication`, `connect_timeout`, `autocommit` or parses `KEY=VALUE;` / `db2://`.
- **Oracle / MSSQL / ODBC / ADBC / Cloud**: `dsn`/`url`/`uri`/`connection_string` and semicolon ODBC strings.

## Adapter-Specific Gotchas

### PostgreSQL Family

- **AsyncPG**: With `enable_json_codecs=True` (default), pass `dict`/`list` or raw `bytes`; JSON `str` double-encodes. `AsyncpgListenerHub` catches `InterfaceError` on released pool proxies (`0.78.0`).
- **Psycopg**: Standalone `autocommit=False` rolls back DML on exit unless you commit, use `transaction()`, or set `autocommit=True`. `enable_alloydb=True` is sync-only (`PsycopgAsyncConfig` raises `ImproperConfigurationError`). `PsycopgDriverFeatures` and `CockroachPsycopgDriverFeatures` expose `enable_free_threaded_pool_tuning=True` (`0.78.0`).
- **Extension probing**: `asyncpg`/`psycopg`/`psqlpy`/`pg8000` probe `pg_extension` (`enable_pgvector`, `enable_paradedb`, `enable_pg_textsearch`) via `build_postgres_extension_probe_names()` / `resolve_postgres_extension_state()`, promoting to `pgvector`, `pg_textsearch` (`<@>` BM25), or `paradedb`. `0.78.0` uses per-instance `_dispatch` overlays instead of mutating `PostgresGenerator.TRANSFORMS`.
- **pg8000**: Sync-only, `libpq`-free; mutually exclusive Cloud SQL/AlloyDB connectors with retry knobs; `tenant_strategy="rls"` requires `pooler_mode="session"`.

### SQLite & DuckDB

- `AiosqliteConfig` replaces `statement_config` immutably and provides `await config.close_pool()`.
- `sqlspec.adapters.duckdb.core`: `ARROW_MIN_ROWS = 64` and `description_has_arrow_divergent_types()`. Queries with `HUGEINT`, `UHUGEINT`, `BIT`, `TIMETZ`, `TIMESTAMP_NS`, `INTERVAL`, `MAP`, `BIGNUM`, `VARINT`, fixed arrays, or nested `UUID` always use `fetchall()`; safe scalars use Arrow only at `>= 64` rows.
- `DuckDBExtensionConfig`: `install=True`, `force_install=True`, `required=True`. `max_idle_task_connections=8` (`0` disables); `enable_arrow_ingest=True` (`>= 64` row inserts use Arrow). Pool shutdown leaves external app-owned connections open.

### ADBC

- Auto-detects `postgresql`, `duckdb`, `sqlite`, `bigquery`, `snowflake`, `flightsql`, `oracle` (`oracle://`, `:1` `POSITIONAL_COLON`, pure Go), `db2` (`db2://`, `?` `QMARK`, pure Go, `aarch64` wheels), `gizmosql` (`auth_type="external"`, `gizmosql_backend="duckdb"|"sqlite"`), `quack` (`quack://`/`quack+tls://`, `token`).
- `AdbcConnectionPool` clone pooling: PG (`>=1.12`), Snowflake (`>=1.11`), SQLite (`>=1.12`, skips unshared `:memory:`), DuckDB (`>=1.0`, disables profiling on release), FlightSQL (`>=1.12`), Oracle (`>=1.0`), Db2 (`>=0.3`). DuckDB `adbc_ingest` chunks at 2,048 rows.
- `0.78.0`: DuckDB ADBC `IO Error` / `Out of Memory` map to `OperationalError` (not `DataError`), preserving `AdbcStatusCode.IO` (`DatabaseConnectionError`) and timeout/cancel.

### OracleDB

- Async pools reject Thick mode. Defaults `fetch_lobs=False` (`str`/`bytes`). Single-row `INSERT` populates `last_inserted_id` via `ROWID`. Only native JSON, `IS JSON` CLOB/BLOB, and OSON auto-decode JSON.
- `sql.merge(..., dialect="oracle")` sizes `JSON_TABLE` strings by UTF-8 bytes (`> 4000` -> `CLOB`, else `VARCHAR2(4000)`). 19c Thick maps `DPI-1050`/`DPI-1066`/`DPY-3043` probes to `OperationalError`.
- Oracle DF-to-Arrow helpers live in `sqlspec.adapters.oracledb.core` (exported on `sqlspec.adapters.oracledb`), not `sqlspec.utils.arrow_helpers` (`0.77.0`).

### IBM Db2 (`db2`, `pydrda`, `arrow_odbc`)

- `db2` (`ibm_db>=3.3.0`) targets LUW 11.5+ (`SYSCAT`); `enable_lowercase_column_names=True`. Do not install `db2-sqlglot-dialect` alongside SQLSpec. Linux prebuilt `ibm_db` wheels are `manylinux_2_34` `x86_64` only; on `aarch64` build with `CLIDRIVER_VERSION=v11.5.9`/`IBM_DB_HOME` or use `pydrda` / `adbc` Db2.
- `pydrda` (pure-Python sync + `drda.aio` async) defaults `autocommit=True`, `enable_lowercase_column_names=True`, supports `rcac`/`global_variable` tenancy, Arrow export, and streaming without `ibm_db`.
- `sqlspec.dialects.db2.DB2` renders `FETCH FIRST n ROWS ONLY`, `SYSIBM.SYSDUMMY1`, `MERGE` upserts, and `for_update(skip_locked=True)` -> `WITH RS USE AND KEEP UPDATE LOCKS SKIP LOCKED DATA`.

### SQL Server, Sybase & SQL Anywhere

- Parameter scanning for `tsql`/`mssql`/`sqlserver`/`sybase`/`ase`/`sqlanywhere` preserves `DECLARE @var` references.
- `PymssqlDriver.select_to_arrow()` queries `sys.dm_exec_describe_first_result_set` when `arrow_schema` is omitted and any column is all-`None` ambiguous `BINARY`/`NUMBER`. `SybaseDriverFeatures.enable_lowercase_column_names` defaults `False`.

### Cloud Warehouses & Spanner

- **Spanner (`sqlspec.adapters.spanner`, `sqlspec.dialects.spanner`)**: Sync + async (`google-cloud-spanner>=3.64.0`); `provide_session()`, `provide_write_session()`, `provide_replica_session()`, `run_in_transaction()`, `execute_partitioned_dml()`, mutations (`write_insert`/`write_upsert`/`write_update`/`write_delete`), `mode="googlesql"|"postgresql"` data dicts, `Spanner`/`Spangres` dialects (Property Graph, `GRAPH_TABLE`, Vector/Search Index, `INTERLEAVE`, `ROW DELETION POLICY`).
- **BigQuery**: `@name`, `STRUCT`/typed empty arrays, Storage Read API, `EXPORT DATA` (`enable_native_storage=True`, `native_export_connection`), Storage Write API (`"PENDING"` atomic default or `"COMMITTED"`).
- **Databricks**: Sync-only (`supports_transactions=False`), `paramstyle="qmark"|"named"`, `tenant_strategy="catalog_schema"`, Volumes Parquet staging (`enable_volume_staging`, `staging_volume_path`, `stage_parquet_threshold_rows=1000`), async warehouse calls (`execute_async_query`, `fetch_async_query_result`, `cancel_query`).
- **Snowflake / Teradata**: `SnowflakeDriverFeatures` (`enable_stage_parquet_load`, `enable_query_tag_correlation`, `snowflake.core.escape_literal_percent`); `TeradataDriverFeatures` (`enable_fastexport`, `enable_fastload`, `query_band`, `vantage` dialect).
