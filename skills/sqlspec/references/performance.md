# Performance & Cloud Controls

- [Native Asyncio Concurrency Bridge](#native-asyncio-concurrency-bridge)
- [Statement Cache & Fetch Tuning](#statement-cache--fetch-tuning)
- [BigQuery Job Controls](#bigquery-job-controls)
- [Spanner Request & Session Controls](#spanner-request--session-controls)

## Native Asyncio Concurrency Bridge

As of `0.77.0`, SQLSpec replaces `anyio` with standard-library `asyncio` helpers in `sqlspec.utils.concurrency` (thin compatibility re-exports remain in `sqlspec.utils.sync_tools`). Select the event loop backend via `SQLSPEC_LOOP` (`auto`, `asyncio`, `uvloop`, `winloop`, `rloop`, `zuvloop`, or `module:factory`).

```python
from concurrent.futures import ThreadPoolExecutor
from sqlspec.utils.sync_tools import async_

executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="sqlspec")
result = await async_(blocking_query, executor=executor)()
```

- Env cap: `SQLSPEC_ASYNC_THREAD_LIMIT=8` (set before first bridge call).
- Programmatic controls: `enable_default_async_thread_pool(max_workers=8)`, `set_default_async_executor(executor)`, `get_default_async_executor()`, `shutdown_default_async_executor(wait=False)`.
- Precedence: `executor=` arg > `set_default_async_executor()` > managed pool (`ThreadPoolExecutor` only, preserving `contextvars`).
- Free-threaded Python (`3.14t`): `PsycopgDriverFeatures` and `CockroachPsycopgDriverFeatures` enable `enable_free_threaded_pool_tuning=True` (`0.78.0`) to scale unset sync pool `max_size` / `num_workers` from `os.cpu_count()`.

## Statement Cache & Fetch Tuning

| Adapter | Knob | Use when | Avoid when |
| --- | --- | --- | --- |
| All drivers | `driver_features={"sqlspec_statement_cache_size": N}` | Repeated raw SQL with simple params (`0` disables) | High-cardinality SQL or DDL churn |
| `asyncpg` | `connection_config={"statement_cache_size": N}` | Long-lived sessions repeating queries | PgBouncer transaction/statement pooling |
| `psycopg` | `connection_config={"prepare_threshold": N}` | Amortizing server-side plans | Rare queries or changing sessions |
| `oracledb` | `connection_config={"stmtcachesize": N}` | Repeated statement text | High cardinality / memory pressure |
| `oracledb` | `driver_features={"arraysize": N, "prefetchrows": N}` | Wide/large round-trip-bound fetches | Single-row lookups |
| `oracledb` | `driver_features={"fetch_lobs": True, "fetch_decimals": True}` | Native LOB locators or decimals | Default `str`/`bytes` materialization |
| `bigquery` | `driver_features={"query_page_size": N, "query_max_results": N}` | Bounded SELECT result fetching | DML/scripts |
| `arrow_odbc` | `driver_features={"chunk_size": N, "max_bytes_per_batch": N, "max_text_size": N, "max_binary_size": N, "fetch_concurrently": bool}` | Arrow batch sizing / latency | Strict fixed batch shapes / no truncation |

## BigQuery Job Controls

Set in `BigQueryConfig.driver_features`:

- `job_retry_deadline` (`<= 0` disables retry wrapper, useful on emulators), `job_result_timeout`, `request_timeout`.
- `enable_query_and_wait`, `query_page_size`, `query_max_results`.
- `enable_storage_write_api`, `storage_write_stream_type` (`"PENDING"` atomic default, or `"COMMITTED"`).
- `enable_native_storage` (`gs://` `LOAD DATA` / `EXPORT DATA`), `native_export_connection` (cross-cloud S3/Azure).

Use standard driver calls (`execute()`, `select()`, `select_to_arrow()`, `select_to_storage()`, `load_from_arrow()`, `load_from_storage()`).

## Spanner Request & Session Controls

Set defaults in `SpannerSyncConfig.driver_features` / `SpannerAsyncConfig.driver_features`: `query_options`, `request_options`, `directed_read_options` (reads only), `retry`, `timeout`, `enable_batch_write_api`.

```python
async with config.provide_session(request_options={"transaction_tag": "orders.write"}, timeout=20.0) as driver:
    await driver.execute("UPDATE orders SET status = @status WHERE id = @id", params, last_statement=True)
```

- `provide_replica_session()` for multi-use snapshot reads (`provide_read_session()` is a deprecated alias); `provide_session()` / `provide_write_session()` for writes/DDL.
- `run_in_transaction(fn, *args, **kwargs)` retries `Aborted` automatically and raises `DeadlockError` only on terminal abort.
- `execute_partitioned_dml(sql, params=None, ...)` returns the lower-bound affected row count.
- Mutation helpers: `write_insert()`, `write_upsert()`, `write_update()`, `write_delete()`.
