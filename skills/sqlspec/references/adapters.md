# SQLSpec Adapter & Driver Registry

## Full Adapter Registry

| Adapter | Registry Key | Dialect | Parameter Style | JSON Strategy | Async | Type Converter |
| --- | --- | --- | --- | --- | --- | --- |
| ADBC | `"adbc"` | dynamic | varies by driver | `helper` | No | Arrow-native |
| AioMySQL | `"aiomysql"` | `mysql` | QMARK input (`?`) → PYFORMAT execution (`%s`) | `helper` | Yes | MySQL native |
| AioSQLite | `"aiosqlite"` | `sqlite` | QMARK (`?`) | `helper` | Yes | Python stdlib |
| Arrow ODBC | `"arrow_odbc"` | dynamic | QMARK (`?`) | `helper` | No | Arrow-native |
| AsyncMy | `"asyncmy"` | `mysql` | PYFORMAT (`%s`) | `helper` | Yes | MySQL native |
| AsyncPG | `"asyncpg"` | `postgres` | NUMERIC (`$1`) | `driver` | Yes | asyncpg codecs |
| BigQuery | `"bigquery"` | `bigquery` | NAMED_AT (`@name`) | `helper` | No | BQ type mapping |
| CockroachDB Asyncpg | `"cockroach_asyncpg"` | `postgres` | NUMERIC (`$1`) | `driver` | Yes | asyncpg codecs |
| CockroachDB Psycopg | `"cockroach_psycopg"` | `postgres` | PYFORMAT (`%s`) | `helper` | Yes | psycopg adapt |
| DuckDB | `"duckdb"` | `duckdb` | QMARK (`?`) | `helper` | No | Arrow-native |
| IBM Db2 | `"db2"` | `db2` | QMARK (`?`) | `helper` | Both | Db2 CLI / DBI |
| MSSQL Python | `"mssql_python"` | `tsql` | QMARK (`?`) | `helper` | No | SQL Server native |
| MysqlConnector | `"mysqlconnector"` | `mysql` | PYFORMAT (`%s`) | `helper` | Both | MySQL native |
| OracleDB | `"oracledb"` | `oracle` | NAMED_COLON (`:name`) | `helper` | Both | Oracle DB API |
| PSQLPy | `"psqlpy"` | `postgres` | NUMERIC (`$1`) | `helper` | Yes | Rust-backed |
| Psycopg | `"psycopg"` | `postgres` | PYFORMAT (`%s`) | `helper` | Both | psycopg adapt |
| PyMSSQL | `"pymssql"` | `tsql` | PYFORMAT (`%s`) input, positional execution | `helper` | No | SQL Server native |
| PyMySQL | `"pymysql"` | `mysql` | PYFORMAT (`%s`) | `helper` | No | MySQL native |
| SAP SQL Anywhere | `"sqlanywhere"` | `sqlanywhere` | QMARK (`?`) | `helper` | No | SQL Anywhere DB-API |
| Snowflake | `"snowflake"` | `snowflake` | PYFORMAT (`%s`) | `helper` | No | Snowflake DB-API |
| Spanner | `"spanner"` | `spanner` | NAMED_AT (`@name`) | `helper` | Both | Spanner proto |
| SQLite | `"sqlite"` | `sqlite` | QMARK (`?`) | `helper` | No | Python stdlib |
| Sybase ASE | `"sybase"` | `sybase` | PYFORMAT (`%s`) | `helper` | No | Sybase TDS / DB-API |
| Teradata Vantage | `"teradata"` | `vantage` | QMARK (`?`) | `helper` | No | Teradata DB-API |

### JSON Strategy

- **`driver`**: The database driver handles JSON serialization natively (AsyncPG, CockroachDB Asyncpg). Zero overhead.
- **`helper`**: SQLSpec serializes JSON values before binding. Works universally.

---

## Capability Snapshot

Check the adapter config flags before building generic tooling:

| Capability | Native adapters | Caveats |
| --- | --- | --- |
| Native row streaming | All adapters except `duckdb` and `spanner` | `select_stream(..., native_only=True)` rejects unsupported adapters. ADBC, Arrow ODBC, `db2`, and `mssql_python` expose native stream implementations. |
| Native Arrow export | All adapters except `db2` and `pymssql` | Availability also requires PyArrow. `supports_arrow_streaming` is a separate capability and is not implied by native table export. For native columnar Arrow reads from Db2, use `arrow_odbc` with the IBM CLI/ODBC driver. |
| Native Arrow import | All adapters except `bigquery`, `db2`, and `pymssql` | Check `config.storage_capabilities()` at runtime. `load_from_records()` normalizes through Arrow. |
| ADK session/event, memory, and artifact stores | Adapter-local `adk` packages, including PostgreSQL, CockroachDB, MySQL, SQLite, Oracle, IBM Db2, DuckDB, ADBC, Arrow ODBC, SQL Server, and Spanner families | Spanner ships concrete `SpannerSyncADKArtifactStore` and `SpannerAsyncADKArtifactStore` alongside sync/async session and memory stores. BigQuery ships `BigQueryADKStore` only as an analytics-replica/telemetry path (not for live low-latency transactional session writes or memory stores). Verify the concrete store export for the selected adapter instead of inferring it from database support. |
| Event transports | PostgreSQL: `notify`, `notify_queue`, `poll_queue`; Oracle: `aq`, `txeventq`, `poll_queue`; others: `poll_queue` | Retired names `listen_notify`, `listen_notify_durable`, and `table_queue` raise configuration errors. |
| Cloud job/session controls | `bigquery`, `spanner` | BigQuery controls live in `BigQueryConfig.driver_features`; Spanner controls live in `SpannerSyncConfig.driver_features` / `SpannerAsyncConfig.driver_features`, per-call kwargs, and `provide_session()` / `provide_write_session()` / `provide_replica_session()`. |

---

## Type Converter Behavior

| Adapter | UUID | datetime | Decimal | JSON | bytes |
| --- | --- | --- | --- | --- | --- |
| AsyncPG | native UUID | native | text | native jsonb | native bytea |
| Psycopg | text adapt | text adapt | numeric adapt | jsonb adapt | bytea adapt |
| DuckDB | string cast | native | native | string | native blob |
| SQLite | string | ISO-8601 string | string | string | blob |
| BigQuery | string | BQ TIMESTAMP | BQ NUMERIC | BQ JSON | BQ BYTES |
| OracleDB | RAW(16) | DATE/TIMESTAMP | NUMBER | CLOB/JSON | RAW/BLOB |
| IBM Db2 | text | native (microsecond) | native | string | BLOB |

---

## When to Choose Which Adapter

### PostgreSQL

- **asyncpg**: Best throughput, native JSON/UUID, and PostgreSQL COPY ingest. Use for high-performance async apps.
- **psycopg**: Broadest compatibility, sync + async, PgBouncer-friendly. Use when you need sync or connection pooling.
- **psqlpy**: Rust-backed async driver. Use when you want Rust performance with Python ergonomics.
- **cockroach_asyncpg / cockroach_psycopg**: CockroachDB-specific. Built-in retry logic for serialization conflicts (`40001`), follower reads.

### MySQL

- **asyncmy**: Async MySQL with good performance. Use for async applications.
- **pymysql**: Pure Python sync driver. Use for simple scripts or when C extensions are unavailable.
- **mysqlconnector**: Oracle's official connector. Use when vendor support matters.

### Enterprise Relational (Oracle / IBM Db2)

- **oracledb**: Thin/Thick sync + async Oracle Database adapter with native JSON/OSON, LOB materialization defaults, and AQ/TxEventQ event transports.
- **db2**: Sync (`Db2SyncConfig`) and async (`Db2AsyncConfig`) IBM Db2 LUW 11.5+ adapter built on `ibm_db` (`ibm_db_dbi`). Pair with `arrow_odbc` when columnar Arrow reads are required.
- **sybase / sqlanywhere**: Sync adapters for SAP Adaptive Server Enterprise (`SybaseSyncConfig`, `SybaseSyncDriver` in `sqlspec.adapters.sybase`) and SAP SQL Anywhere (`SqlAnywhereSyncConfig`, `SqlAnywhereSyncDriver` in `sqlspec.adapters.sqlanywhere`), paired with first-party `Sybase` and `SQLAnywhere` SQLGlot dialects (`sqlspec.dialects.sybase`) and Litestar, Events, and ADK extension stores.

### SQLite

- **sqlite**: Sync stdlib driver. Use for local apps, CLIs, embedded use.
- **aiosqlite**: Async wrapper around stdlib. Use when you need async with SQLite.

### Cloud / Analytical

- **bigquery**: Google BigQuery jobs API (requires `commit_mode="manual"` in web framework extensions). Use Storage Read API for large Arrow datasets.
- **snowflake**: `SnowflakeConfig` / `SnowflakeDriver` (`sqlspec[snowflake]`) for Snowflake data cloud via `snowflake-connector-python`.
- **spanner**: Google Cloud Spanner with proto-based types and native read-replica sessions (`provide_replica_session`). Globally distributed.
- **teradata**: `TeradataConfig` / `TeradataDriver` (`sqlspec[teradata]`) for Teradata Vantage using the `vantage` SQLGlot dialect and query band helpers (`format_query_band`).
- **duckdb**: In-process OLAP. Native Arrow, zero-copy transfers.
- **adbc**: Apache Arrow Database Connectivity. Use for Arrow-first pipelines.

### Read Replicas & Pool Resilience

All 24 adapters support `ReplicaGroup` / `ReplicaSpec` read-replica configurations with `provide_replica_session()`, `provide_routing_session()`, `RoutingContext`, and `SQLSpecRoutingMiddleware` (including HMAC-signed read-after-write primary pinning via `sign_primary_pin` / `verify_primary_pin`). `AsyncpgDriverFeatures` and `PyMysqlDriverFeatures` also expose transient connector retry knobs (`connector_retry_count=3`, `connector_retry_delay=0.5`, `connector_retry_max_delay=5.0`) and `reset_session_on_release`.

### Testing

- **sqlite / aiosqlite**: Use for local integration tests that need a real SQL engine. `AiosqliteConfig` updates `statement_config` via `statement_config.replace(...)` without mutating the shared module-level default and exposes `await config.close_pool()` for primary and replica pool teardown.
- **driver fakes**: Use project-local fakes for unit tests that should not exercise SQLSpec's adapter layer.

---

## Specific Adapter Notes

### ADBC

- Optimized for Arrow framework transfers; prefer `select_to_arrow()` over row-based methods.
- Supports pip-installable ADBC drivers with automatic dialect and parameter-style detection:
  - **Core analytical & relational**: `adbc-driver-postgresql` (`postgres`), `adbc-driver-duckdb` (`duckdb`), `adbc-driver-sqlite` (`sqlite`), `adbc-driver-bigquery` (`bigquery`), `adbc-driver-snowflake` (`snowflake`), and `adbc-driver-flightsql` (`flightsql` / `duckdb`).
  - **Oracle (`adbc-driver-oracle`)**: `oracle://` URIs or `driver_name="oracle"` / `"oracledb"`, resolved via `adbc_driver_oracle.dbapi.connect` (pure Go wire protocol — no Oracle Instant Client required), `:1, :2` (`POSITIONAL_COLON`) parameter binding, and `enable_lowercase_column_names=True` by default.
  - **IBM Db2 (`adbc-driver-db2`)**: `db2://` URIs or `driver_name="db2"` / `"ibmdb2"` / `"ibm_db"`, resolved via `adbc_driver_db2.dbapi.connect` (pure Go DRDA driver with prebuilt Linux `aarch64` wheels), `?` (`QMARK`) parameter binding, and `enable_lowercase_column_names=True` by default.
  - **GizmoSQL (`adbc-driver-gizmosql`)**: `gizmosql://` / `gizmo://` URIs or `driver_name="gizmosql"` / `"gizmo"`, preferring `adbc_driver_gizmosql.dbapi.connect` when installed with fallback to `adbc_driver_flightsql.dbapi.connect`. Supports `auth_type="external"` (`adbc.gizmosql.auth_type`) for OAuth/SSO and `gizmosql_backend="duckdb" | "sqlite"` dialect selection.
  - **Quack (`adbc-driver-quack`)**: `quack://` / `quack+tls://` URIs or `driver_name="quack"`, resolved via `adbc_driver_quack.dbapi.connect` with `token` (`adbc.quack.token`) authentication for remote DuckDB `quack` servers.
- FlightSQL supports TLS/mTLS, RPC timeouts, message size, cookies, and headers via connection parameters (with native `db_kwargs` taking precedence).

### AsyncPG, Psycopg & PostgreSQL Extension Dialects

- **AsyncPG native JSONB (`bytes` / objects vs `str`)**: With `enable_json_codecs=True` (default), pass Python `dict`/`list` objects or raw JSON `bytes` (`b'{"k":1}'`). Passing a pre-dumped JSON `str` causes `asyncpg`'s binary `jsonb` encoder to double-encode it as a JSON string literal.
- **Psycopg `autocommit=False` & AlloyDB**: Outside framework middleware, psycopg3 defaults to `autocommit=False`, so a standalone DML statement inside `async with config.provide_session() as db:` opens an implicit transaction and rolls back on exit unless you call `await db.commit()`, wrap writes in `async with db.transaction():`, or set `connection_config={"autocommit": True}`. Passing `driver_features={"enable_alloydb": True}` to `PsycopgAsyncConfig` raises `ImproperConfigurationError` (`enable_alloydb` is sync-only on `PsycopgSyncConfig`).
- **Modular PostgreSQL extension probing**: on first connection, PostgreSQL adapters (`asyncpg`, `psycopg`, `psqlpy`) probe `pg_extension` for enabled extensions (`enable_pgvector=True` -> `"vector"`, `enable_paradedb=True` -> `"pg_search"`, `enable_pg_textsearch=True` -> `"pg_textsearch"`) via `build_postgres_extension_probe_names()` and `resolve_postgres_extension_state()`.
- When detected, the statement dialect promotes automatically from `"postgres"` to `"paradedb"` (`ParadeDB`), `"pg_textsearch"` (`PGTextSearch`, supporting the `<@>` BM25 ranking operator and pgvector operators), or `"pgvector"` (`PGVector`). All custom dialects are exported from `sqlspec.dialects` (`DB2`, `PGTextSearch`, `PGVector`, `ParadeDB`, `SQLAnywhere`, `Spangres`, `Spanner`, `Sybase`).

### Connection Parameter Aliases & DSN Normalization

Every adapter normalizes common `connection_config` parameter aliases and DSN strings (via adapter `build_connection_config` and `sqlspec.utils.config_tools` helpers `normalize_connection_config`, `parse_mysql_dsn`, and `parse_odbc_connection_string`):

- **PostgreSQL / CockroachDB (`asyncpg`, `psycopg`, `psqlpy`, `cockroach_*`)**: normalizes `dsn` / `conninfo` / `url` / `connection_string`, `database` / `dbname` / `db`, and `user` / `username` into the driver's native keyword arguments.
- **SQLite / DuckDB (`sqlite`, `aiosqlite`, `duckdb`)**: normalizes `database` / `path` / `uri` / `dsn` and strips `sqlite://` or `duckdb://` URI prefixes when appropriate.
- **MySQL (`asyncmy`, `aiomysql`, `pymysql`, `mysqlconnector`)**: parses `mysql://` DSNs (`parse_mysql_dsn`) and normalizes `user` / `username`, `password` / `passwd`, `database` / `db`.
- **IBM Db2 (`db2`)**: `Db2ConnectionParams` (`database`, `hostname`, `port`, `protocol`, `user`, `password`, `current_schema`, `security`, `ssl_server_certificate`, `authentication`, `connect_timeout`, `autocommit`, `dsn`, `extra`) renders IBM CLI keywords (`DATABASE`, `HOSTNAME`, `PORT`, `PROTOCOL`, `UID`, `PWD`, `CURRENTSCHEMA`, `SECURITY`, `SSLSERVERCERTIFICATE`, `AUTHENTICATION`, `CONNECTTIMEOUT`) or parses `KEY=VALUE;...` strings and `db2://...` URLs via `build_connection_config`.
- **OracleDB / PyMSSQL / MSSQL / Arrow ODBC / ADBC / BigQuery / Spanner**: normalizes DSN/URI aliases (`dsn` / `url` / `uri` / `connection_string`), user/password/database keys, and semicolon-delimited ODBC strings (`parse_odbc_connection_string`).

### DuckDB

- Native Apache Arrow support for `select_to_arrow()` and `load_from_arrow()`.
- **Unified native `fetchall()` Python type contract**: `sqlspec.adapters.duckdb.core` enforces `ARROW_MIN_ROWS = 64` and `description_has_arrow_divergent_types(description)`. Result sets containing Arrow-divergent types (`HUGEINT`, `UHUGEINT`, `BIT`, `TIMETZ`, `TIMESTAMP_NS`, `INTERVAL`, `MAP`, `BIGNUM`, `VARINT`, fixed-size arrays, or nested `UUID`) always use `fetchall()` so native Python types are preserved; safe scalar queries use Arrow materialization only when the row count reaches `ARROW_MIN_ROWS` (64).
- Direct object-store routing for `load_from_storage()` and `select_to_storage()` (`s3://`, `gs://`, `gcs://`, `r2://`) when native DuckDB secrets are configured.
- `DuckDBExtensionConfig` separates install and load lifecycle: `install=True` forces an `install_extension()` call, `force_install=True` reinstalls, and `required=True` turns load/install failures from best-effort warnings into exceptions.

### Cloud Spanner (`sqlspec.adapters.spanner` & `sqlspec.dialects.spanner`)

- Ships both synchronous (`SpannerSyncConfig`, `SpannerSyncDriver`, `SpannerSyncConnection`, `SpannerSyncCursor`, `SpannerSyncExceptionHandler`) and native AsyncIO (`SpannerAsyncConfig`, `SpannerAsyncDriver`, `SpannerAsyncConnection`, `SpannerAsyncCursor`, `SpannerAsyncExceptionHandler`) adapters built on `google-cloud-spanner>=3.64.0` (`SpannerAsyncClient`).
- Both configs and drivers expose `provide_session()`, `provide_write_session()`, `provide_replica_session()` (with `provide_read_session()` retained as a deprecated alias), `run_in_transaction()`, `execute_partitioned_dml()`, and mutation helpers (`write_insert()`, `write_upsert()`, `write_update()`, `write_delete()`).
- Exports `SpannerSyncDataDictionary` and `SpannerAsyncDataDictionary` (`sqlspec.adapters.spanner.data_dictionary`) with `mode="googlesql"` or `"postgresql"` (`spangres`), covering `property_graphs`, `change_streams`, `sequences`, `ddl`, and `system` metadata domains.
- Ships first-party extension stores across sync and async configs:
  - **Litestar sessions**: `SpannerSyncStore`, `SpannerAsyncStore`, `SpannerLitestarConfig` (`sqlspec.adapters.spanner.litestar`)
  - **Events queue**: `SpannerSyncEventQueueStore`, `SpannerAsyncEventQueueStore` (`sqlspec.adapters.spanner.events`) with hash-shard prefixing (`shard_count`), covering index (`STORING` / `INCLUDE`), native `ROW DELETION POLICY` (`TTL INTERVAL` on `spangres`), and `EventRuntimeHints(cleanup_on_ack=False, use_run_in_transaction=True)`
  - **Google ADK**: `SpannerSyncADKStore`, `SpannerAsyncADKStore`, `SpannerSyncADKMemoryStore`, `SpannerAsyncADKMemoryStore`, `SpannerSyncADKArtifactStore`, `SpannerAsyncADKArtifactStore`, `SpannerADKConfig`, `SpannerADKRetentionConfig` (`sqlspec.adapters.spanner.adk`)
- **Built-in `spanner` and `spangres` SQLGlot dialects (`sqlspec.dialects.spanner`)**: exports `Spanner`, `Spangres`, `SpannerPropertyGraph`, `SpannerGraphTable`, expression classes (`ApproxCosineDistance`, `CosineDistance`, `DotProduct`, `EuclideanDistance`, `GetNextSequenceValue`, `Score`, `ScoreNgrams`, `Search`, `SearchSubstring`, `Snippet`, `TokenizeFulltext`, `TokenizeNgrams`, `TokenizeSubstring`), and builder helpers (`graph_table`, `snippet`, `score_ngrams`, `score`, `approx_cosine_distance`, `cosine_distance`, `dot_product`, `euclidean_distance`, `get_next_sequence_value`, `search`, `search_substring`, `tokenize_fulltext`, `tokenize_ngrams`, `tokenize_substring`). Parses and transpiles `CREATE/DROP PROPERTY GRAPH`, `GRAPH_TABLE(... MATCH ... COLUMNS (...))`, `CREATE/DROP VECTOR INDEX` (`IF NOT EXISTS`, `STORING`), `DROP SEARCH INDEX`, `INTERLEAVE IN [PARENT]`, `ROW DELETION POLICY` / `TTL INTERVAL`, and `HIDDEN` `TOKENLIST` columns.

### BigQuery

- Uses `google-cloud-bigquery` job execution model.
- Recommends Storage Read API for large Arrow dataset extraction and `EXPORT DATA` (`enable_native_storage=True` default, plus `native_export_connection` for cross-cloud S3/Azure exports) for `select_to_storage()`.
- Supports explicit `STRUCT` parameters, typed empty arrays, and configurable Storage Write API stream modes (`storage_write_stream_type="PENDING" | "COMMITTED"`, defaulting to atomic `"PENDING"`).
- Parameter style `@name` requires NAMED_AT binding.

### CockroachDB

- Built-in retry logic for serialization conflicts (`40001`).
- Follower reads capability for reduced query latency and opt-in `enable_export_into` / `enable_import_into` storage bridge paths.
- Available in both asyncpg and psycopg variants.

### OracleDB

- Supports both sync and async modes via `oracledb` thin/thick client (async pools reject Thick mode before opening).
- Named parameter binding with `:name` style.
- Defaults `fetch_lobs=False`, which materializes supported LOBs as `str` or `bytes`. Set `fetch_lobs=True` only when code needs native LOB locators.
- Single-row `INSERT` statements populate `SQLResult.last_inserted_id` via Oracle `ROWID` when available.
- Native JSON, `IS JSON` CLOB/BLOB, and OSON columns decode through metadata-aware handlers. Plain CLOB/BLOB values are never JSON-decoded by content heuristics.
- `sql.merge(..., dialect="oracle")` sizes `JSON_TABLE` string projections by UTF-8 byte length (`len(value.encode("utf-8")) > 4000` -> `CLOB`, otherwise `VARCHAR2(4000)`).
- Event channels support opt-in `aq` and `txeventq`; `poll_queue` remains the Oracle default.

### SQL Server / Sybase / SQL Anywhere (`mssql_python`, `pymssql`, `sybase`, `sqlanywhere`)

- Parameter scanning for `tsql`, `mssql`, `sqlserver`, `sybase`, `ase`, and `sqlanywhere` detects `DECLARE @var ...` declarations outside strings, comments, and quoted identifiers and preserves `@var` references instead of rewriting them as bind placeholders.

### Snowflake & Teradata (`snowflake`, `teradata`)

- `SnowflakeConfig` (`sqlspec.adapters.snowflake`) supports `SnowflakeDriverFeatures` (`enable_lowercase_column_names`, `enable_stage_parquet_load`, `stage_parquet_threshold_rows`, `enable_json_deserialization`, `enable_query_tag_correlation`, `enable_events`, `events_backend`, `tenant_strategy`) and ships `SnowflakeADKStore` / `SnowflakeADKMemoryStore` in `sqlspec.adapters.snowflake.adk`.
- `TeradataConfig` (`sqlspec.adapters.teradata`) supports `TeradataDriverFeatures` (`arraysize`, `enable_lowercase_column_names`, `enable_fastexport`, `enable_fastload`, `query_band`, `enable_events`, `events_backend`) and ships `TeradataADKStore` / `TeradataADKMemoryStore` in `sqlspec.adapters.teradata.adk`.

### IBM Db2 (`sqlspec.adapters.db2` & `sqlspec.dialects.db2`)

- Targets **Db2 for Linux, UNIX and Windows (LUW) 11.5+** (`SYSCAT` catalog reflection); Db2 for z/OS and Db2 for IBM i are not supported.
- Exports `Db2SyncConfig`, `Db2SyncDriver`, `Db2AsyncConfig`, `Db2AsyncDriver`, `Db2ConnectionParams`, `Db2PoolParams`, `Db2AsyncPoolParams`, `Db2DriverFeatures`, `Db2SyncDataDictionary`, `Db2AsyncDataDictionary`, `Db2VersionInfo`, `build_connection_config`, and `default_statement_config`.
- `Db2DriverFeatures` supports `enable_lowercase_column_names` (defaults to `True`, normalizing implicit uppercase `SYSCAT`/result column names while preserving quoted mixed-case names), `on_connection_create`, `json_serializer`, `json_deserializer`, `enable_events`, and `events_backend` (`"poll_queue"`).
- **Built-in `db2` SQLGlot dialect (`sqlspec.dialects.db2.DB2`, `DB2Tokenizer`)**: renders `FETCH FIRST n ROWS ONLY` and `OFFSET m ROWS FETCH NEXT n ROWS ONLY` paging, `SYSIBM.SYSDUMMY1` for `SELECT` without `FROM`, special registers (`CURRENT TIMESTAMP`, `CURRENT DATE`, `CURRENT SCHEMA`, `CURRENT SERVER`, `CURRENT TIMEZONE`), labeled durations, `MERGE` upserts (`sql.upsert(..., dialect="db2")`), and translates query-builder row locks (`for_update()` -> `WITH RS USE AND KEEP UPDATE LOCKS`, `for_share()` -> `WITH RS USE AND KEEP SHARE LOCKS`, `skip_locked=True` -> `SKIP LOCKED DATA`). Do not install `db2-sqlglot-dialect` alongside SQLSpec (conflicts on the `db2` entry point and `sqlglot` version pin).
- **Linux `aarch64` / platform wheel note for `ibm-db>=3.3.0`**: `sqlspec[db2]` installs `ibm_db>=3.3.0`, which publishes prebuilt Linux wheels only for `manylinux_2_34` `x86_64` (bundled `clidriver` requires glibc 2.34+). On Linux `aarch64` or other platforms without prebuilt wheels, `pip`/`uv` builds `ibm_db` from source and requires `CLIDRIVER_VERSION=v11.5.9` or `IBM_DB_HOME` pointing at an existing Db2 client installation; multi-arch projects commonly guard `ibm-db>=3.3.0` with a platform marker (`platform_machine != 'aarch64'`).
- **Arrow ODBC Db2 support**: `arrow_odbc` also supports IBM Db2 through the IBM CLI/ODBC driver (detecting the `db2` dialect strictly from the ODBC driver name, defaulting `enable_lowercase_column_names=True`, and supporting Litestar, Events, and ADK stores).
