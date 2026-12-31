# Architecture & Caching

- [Execution Pipeline](#execution-pipeline)
- [CacheConfig & Namespaces](#cacheconfig--namespaces)
- [Shared StatementCacheHolder & AST Sharing](#shared-statementcacheholder--ast-sharing)
- [Concurrency Runtime](#concurrency-runtime)
- [Monitoring & Mypyc Builds](#monitoring--mypyc-builds)

## Execution Pipeline

`Raw SQL / Builder / SQL File` -> immutable `SQL` -> sqlglot AST (parse, validate, transpile) -> parameter style binding -> driver execution -> `SQLResult` / `ArrowResult` / scalar.

All statement operations return new `SQL` objects; parsing, transformation, and validation run in a single pass.

## CacheConfig & Namespaces

`NamespacedCache` manages five LRU+TTL namespaces (`statement`, `builder`, `expression`, `file`, `optimized`) with a one-hour default TTL. `CacheConfig` groups them globally (no per-namespace TTL objects):

```python
from sqlspec import CacheConfig, SQLSpec

db_manager = SQLSpec()
db_manager.update_cache_config(
    CacheConfig(
        compiled_cache_enabled=True,
        sql_cache_enabled=True,
        fragment_cache_enabled=True,
        optimized_cache_enabled=True,
        sql_cache_size=2_000,
        fragment_cache_size=5_000,
        optimized_cache_size=2_000,
    )
)
```

`update_cache_config()` replaces the process-global configuration and clears existing caches. `SQLFileLoader` compares an MD5 content checksum before reusing entries in the `file` namespace.

## Shared StatementCacheHolder & AST Sharing

- Each database config creates one `StatementCacheHolder` shared across all its sessions and tracked via a `WeakSet` (`sqlspec.core.cache._statement_cache_holders`, changed from `WeakKeyDictionary` in `0.77.0`) so disposed configs reclaim memory automatically.
- It owns the raw-statement `QueryCache` (sized by `driver_features={"sqlspec_statement_cache_size": N}`; `0` disables), compiled `_statement_cache`, shared `rebind_processor`, `_execute_many_cache`, `_row_count_hints`, and `_bulk_insert_sql`.
- `QueryCache.get` promotes non-last keys after two consecutive below-capacity hits under lock, avoiding alternating-query eviction stalls.
- `StatementConfig` caps dialect variant caching at 32 entries. `clear_all_caches()` clears statement, rebind, type-coercion, and NULL-pruning caches together.
- Compiled `ProcessedState` shares cached SQLGlot ASTs (`expression_is_shared=True`); `SQL.expression` and `SQL.statement_expression` copy lazily via `ProcessedState.ensure_owned_expression()`.
- Parameterless `()` and scalar-positional cache hits execute on the fast path even when spans, observers, or lifecycle hooks are enabled.

## Concurrency Runtime

As of `0.77.0`, SQLSpec has zero runtime `anyio` dependency. Event-loop discovery, thread bridging, portals, and cancellation-safe cleanup live in `sqlspec.utils.concurrency` (`create_event_loop`, `create_runner`, `run_async`, `shield_cleanup`, `checkpoint`, `current_task_id`, `PortalProvider`, `PortalManager`, `CapacityLimiter`, `SyncLoopShardedResource`, `AsyncLoopShardedResource`). Select loop backends via `SQLSPEC_LOOP` (`auto`, `asyncio`, `uvloop`, `winloop`, `rloop`, `zuvloop`, or `module:factory`).

## Monitoring & Mypyc Builds

```python
stats = db_manager.get_cache_stats()
db_manager.log_cache_stats()
db_manager.reset_stats_only()
```

Each entry reports `hits`, `misses`, `evictions`, `total_operations`, `memory_usage`, and `hit_rate`. For compiled wheel builds, set `HATCH_BUILD_HOOKS_ENABLE=1 uv build --wheel`. Prefer primitive types, module-scope SQL constants, `copy=False` sqlglot mutations, `execute_many()` with tuples, and `select_to_arrow()` for large reads.
