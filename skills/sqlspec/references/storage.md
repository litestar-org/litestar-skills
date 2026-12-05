# SQLSpec Storage

SQLSpec has two distinct storage concerns:

1. `sqlspec.storage` moves Arrow/row payloads between drivers and object stores.
2. Adapter `extension_config` controls the database tables used by ADK, Litestar sessions, and durable event queues.

Do not treat extension stores as `sqlspec.storage` backends.

## Object-Store Registry

`StorageRegistry` resolves a URI or registered alias to one of three backends:

| Backend | Use |
| --- | --- |
| `LocalStore` | Zero-dependency local filesystem access |
| `ObStoreBackend` | Preferred object-store implementation when `obstore` supports the URI |
| `FSSpecBackend` | Fallback and support for HTTP, HTTPS, FTP, SFTP, and SSH |

```python
from sqlspec.storage import StorageRegistry


registry = StorageRegistry()
registry.register_alias(
    "exports",
    "s3://analytics-bucket",
    base_path="daily",
)
# Register a custom StorageBackendFactory instance (pass overwrite=True to replace)
registry.register_backend("custom", custom_backend_factory, overwrite=False)
assert registry.is_backend_registered("custom")
registered = registry.list_backends()
registry.unregister_backend("custom")
registry.clear_backends()  # Evicts custom backend registrations and cached instances

store = registry.get("exports")
```

Install `sqlspec[obstore]` or `sqlspec[fsspec]` for cloud storage. Local paths always have the built-in local fallback. Pass `backend="local"`, `"obstore"`, or `"fsspec"` only when backend selection must be explicit. Streaming sinks implement `DirectStreamWriteProtocol` / `WritableBytesSink` / `AsyncWritableBytesSink`; storage writes accept `overwrite: bool = True` and raise `FileExistsInStorageError` when `overwrite=False` on an existing target.

## Storage Pipelines

`SyncStoragePipeline` and `AsyncStoragePipeline` implement staging, partition fan-out, cleanup, CSV/JSON/NDJSON/Arrow/Parquet payload handling, and telemetry. Driver methods such as `select_to_storage()`, `load_from_arrow()`, `load_from_storage()`, and `load_from_records()` use the same bridge vocabulary:

- `StorageCapabilities` describes the selected driver's supported import/export paths.
- `StorageDestination` and `StorageFormat` (`"parquet"`, `"csv"`, `"jsonl"`, `"arrow"`, `"ndjson"`) type destination URIs and payload formats.
- `ResolvedStorageTarget` and `resolve_storage_path()` resolve local paths, cloud URIs, and registered `StorageRegistry` aliases into concrete backend + path targets.
- `StorageBridgeJob` and `StorageTelemetry` report operation status, `rows_processed`, `bytes_processed`, `duration_s`, `format`, and adapter-specific `extra` metadata.

Check the adapter capability matrix before calling driver storage methods. A method existing on the shared driver base does not mean every adapter has a native or supported implementation.

## Bridge Diagnostics

```python
from sqlspec.storage import (
    get_storage_bridge_diagnostics,
    get_storage_bridge_metrics,
    reset_storage_bridge_metrics,
)


metrics = get_storage_bridge_metrics()
diagnostics = get_storage_bridge_diagnostics()
reset_storage_bridge_metrics()
```

The process-level metrics report bytes written and partitions created. Diagnostics add serializer-cache metrics. Treat them as in-process diagnostics, not a durable job registry.

## Extension-Table Storage

Put database-table settings under the matching extension block:

```python
from sqlspec.adapters.asyncpg import AsyncpgConfig


config = AsyncpgConfig(
    connection_config={"dsn": "postgresql://localhost/app"},
    extension_config={
        "litestar": {
            "session_table": "litestar_session",
            "manage_schema": True,
        },
        "events": {
            "backend": "notify_queue",
            "queue_table": "sqlspec_event_queue",
            "manage_schema": True,
        },
        "adk": {
            "session_table": "adk_session",
            "events_table": "adk_event",
            "memory_table": "adk_memory",
            "manage_schema": True,
        },
    },
)
```

SQLSpec validates backend-specific extension storage keys. Unknown keys and options that the selected backend cannot honor raise `ImproperConfigurationError`; they are not ignored.

Schema lifecycle controls are:

- `manage_schema`: reconcile the canonical extension schema.
- `create_schema`: allow creation when a table is absent.
- `run_migrations`: run the extension's migration lifecycle where supported.

Additive reconciliation creates missing tables and columns. Renames, drops, and incompatible type changes require an explicit migration.

Backend-specific tuning includes PostgreSQL table/autovacuum settings, MySQL and MariaDB table/index options, BigQuery partition settings, Spanner sharding/table/index options, CockroachDB session hash sharding and row TTL, SQLite PRAGMA profiles, and Oracle compression/partitioning/In-Memory/table options. Use only keys documented by the selected adapter.

## ADK and Framework Stores

Adapter-local `adk`, `events`, and `litestar` packages expose concrete database stores. Instantiate them only when integrating those systems directly; normal framework and ADK integrations construct them from the registered adapter config.

BigQuery ships `BigQueryADKStore` only as an analytics-replica/telemetry path and does not provide an OLTP ADK session or memory backend. Cloud Spanner ships concrete `SpannerSyncADKArtifactStore` and `SpannerAsyncADKArtifactStore` in `sqlspec.adapters.spanner.adk` alongside its sync/async session and memory stores; other adapters expose the `BaseAsyncADKArtifactStore` / `BaseSyncADKArtifactStore` contracts for custom metadata stores.

## Cross References

- [adapters.md](adapters.md) — adapter and native capability matrix.
- [arrow.md](arrow.md) — Arrow result/export behavior.
- [bulk-ingest.md](bulk-ingest.md) — adapter-supported ingest paths.
- [events.md](events.md) — event transport and durable-queue semantics.
- [adk.md](adk.md) — ADK session and memory stores.
