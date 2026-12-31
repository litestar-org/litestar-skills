# SQLSpec Storage

- [Object-Store Registry (`0.77.1` & `0.78.0`)](#object-store-registry-0771--0780)
- [Storage Pipelines & Diagnostics](#storage-pipelines--diagnostics)
- [Extension-Table Storage](#extension-table-storage)

`sqlspec.storage` moves Arrow/row payloads between drivers and object stores. `extension_config` configures database tables for Litestar sessions, event queues, and legacy ADK stores. Do not conflate the two.

## Object-Store Registry (`0.77.1` & `0.78.0`)

`StorageRegistry` resolves URIs or aliases to `LocalStore` (zero-dep local FS), `ObStoreBackend` (`sqlspec[obstore]`, preferred for `s3://`/`gs://`/`az://`), or `FSSpecBackend` (`sqlspec[fsspec]`, HTTP/SFTP/SSH fallback).

```python
from sqlspec.storage import StorageRegistry

registry = StorageRegistry()
registry.register_alias("exports", "s3://analytics-bucket", base_path="daily")
registry.register_backend("custom", custom_backend_factory, overwrite=False)
assert registry.is_backend_registered("custom")
backends = registry.list_backends()
registry.unregister_backend("custom")
registry.clear_backends()
store = registry.get("exports")
```

- Pass `backend="local" | "obstore" | "fsspec"` only when explicit backend selection is required. Writes accept `overwrite: bool = True` and raise `FileExistsInStorageError` when `overwrite=False` on an existing key.
- **`0.77.1` backend-relative keys**: `list_objects_sync()`, `list_objects_async()`, and `glob_sync()` on `FSSpecBackend`, `ObStoreBackend`, and `LocalStore` return sorted POSIX keys relative to backend root and `base_path` (no bucket/root/base prefix or root marker). Remove any caller-side prefix-stripping workarounds before passing keys back to reads or `resolve_uri()`.
- **`0.78.0` safe deletes**: `delete_sync(..., missing_ok=False)` and `delete_async(..., missing_ok=False)` support `missing_ok`; `delete_many_sync()` and `delete_many_async()` default to `missing_ok=True`. `ObStoreBackend` supports `recursive=True` on non-local stores with prefix-boundary filtering and root refusal. `sqlspec.storage.errors.is_missing_error()` normalizes `gcsfs` batch HTTP 404 `OSError` and `HttpError(code=404)` to `FileNotFoundInStorageError` (403/500 stay `StorageOperationFailedError`).

## Storage Pipelines & Diagnostics

`SyncStoragePipeline` / `AsyncStoragePipeline` handle staging, partition fan-out, cleanup, and telemetry. Shared types: `StorageCapabilities`, `StorageDestination`, `StorageFormat` (`"parquet"`, `"csv"`, `"jsonl"`, `"arrow"`, `"ndjson"`), `ResolvedStorageTarget`, `resolve_storage_path()`, `StorageBridgeJob`, `StorageTelemetry`.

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

Check `config.storage_capabilities()` before calling driver bridge methods (see [arrow.md](arrow.md), [bulk-ingest.md](bulk-ingest.md)).

## Extension-Table Storage

```python
config = AsyncpgConfig(
    connection_config={"dsn": "postgresql://localhost/app"},
    extension_config={
        "litestar": {"session_table": "litestar_session", "manage_schema": True},
        "events": {"backend": "notify_queue", "queue_table": "sqlspec_event_queue", "manage_schema": True},
    },
)
```

Unknown or unsupported backend-specific storage keys raise `ImproperConfigurationError`. Lifecycle flags: `manage_schema` (additive reconciliation), `create_schema`, `run_migrations`. Renames, drops, and incompatible type changes require explicit migrations (see [migrations.md](migrations.md), [events.md](events.md), and deprecated [adk.md](adk.md)).
