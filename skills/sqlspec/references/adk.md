# SQLSpec ADK Extension (Deprecated)

> **Deprecated in SQLSpec `0.77.0` (retained in `0.78.0` for non-breaking compatibility).** Every public entry point in `sqlspec.extensions.adk`, `ADKConfig`, `extension_config["adk"]`, adapter `*ADK*Store` classes, maintenance pruning helpers, and `sqlspec adk` CLI commands emit `DeprecationWarning`.

- [Migration to `google-adk` Built-Ins](#migration-to-google-adk-built-ins)
- [Store & Service Surface](#store--service-surface)
- [Bounded Reads & State Scoping](#bounded-reads--state-scoping)
- [Maintenance & CLI](#maintenance--cli)
- [Adapter Caveats](#adapter-caveats)

## Migration to `google-adk` Built-Ins

For new projects and upgrades, use `google-adk`'s first-party persistence backends instead of `sqlspec.extensions.adk`:

| Legacy SQLSpec API | `google-adk` replacement |
| --- | --- |
| `SQLSpecSessionService` | `DatabaseSessionService` / `SqliteSessionService` |
| `SQLSpecMemoryService` / `SQLSpecSyncMemoryService` | `SqliteMemoryService` |
| `SQLSpecArtifactService` | `GcsArtifactService` / `FileArtifactService` / `FsspecArtifactService` |

The remainder of this document is strictly for maintaining existing `sqlspec.extensions.adk` deployments until migration is complete.

## Store & Service Surface

`sqlspec.extensions.adk` targets `google-adk>=2.14.1` and pairs async/sync adapter stores under `sqlspec.adapters.<adapter>.adk` with ADK services:

| Store base | Service | Record `TypedDict` |
| --- | --- | --- |
| `BaseAsyncADKStore` / `BaseSyncADKStore` | `SQLSpecSessionService` | `StoredSession`, `StoredEvent` |
| `BaseAsyncADKMemoryStore` / `BaseSyncADKMemoryStore` | `SQLSpecMemoryService`, `SQLSpecSyncMemoryService` | `StoredMemory` |
| `BaseAsyncADKArtifactStore` / `BaseSyncADKArtifactStore` | `SQLSpecArtifactService` | `StoredArtifact` |

Schema table names are configured under `extension_config["adk"]` (`session_table`, `events_table`, `app_state_table`, `user_state_table`, `metadata_table`, `memory_table`, `artifact_table`, `owner_id_column`, `migration_mode="reconcile"|"versioned"`, `enable_replica_reads`, `default_replica_group`). Call `await store.ensure_tables()` when bootstrapping directly, or include `"adk"` in `migration_config["include_extensions"]`.

`SQLSpecSessionService` accepts both async and sync stores (sync calls run through SQLSpec's bounded async bridge).

## Bounded Reads & State Scoping

```python
from google.adk.sessions.base_session_service import GetSessionConfig

session = await service.get_session(
    app_name="support-bot",
    user_id=user_id,
    session_id=session_id,
    config=GetSessionConfig(num_recent_events=200),
)
recent = await service.list_sessions(
    app_name="support-bot",
    user_id=user_id,
    order_by="update_time",
    descending=True,
    limit=20,
    offset=0,
)
```

- `list_sessions()` accepts only `"create_time"` or `"update_time"` for `order_by`; positive `offset` requires a finite `limit`.
- `SQLSpecSessionService.append_event()` uses `append_event_and_update_state(app_state_delta=..., user_state_delta=...)` atomically.
- `sqlspec.extensions.adk.converters` strips `temp:` state (`filter_temp_state`), splits/merges `app:`/`user:`/`temp:` prefixes (`split_scoped_state`, `merge_scoped_state`), and emits optimistic-concurrency markers (`compute_update_marker`).

## Maintenance & CLI

Retention helpers return `PruneReport` (`deleted_count`, `elapsed_ms`, `table`):

- `prune_sessions(target, idle_days=..., app_name=...)` / `prune_sessions_sync(...)`
- `prune_events(target, older_than_days=..., app_name=...)` / `prune_events_sync(...)`
- `prune_memory(target, older_than_days=..., app_name=..., scope="user"|"app"|"all")` / `prune_memory_sync(...)`
- `prune_artifacts(service, older_than_days=..., app_name=...)` / `prune_artifacts_sync(...)` (requires `SQLSpecArtifactService` to delete object bytes)
- `prune_user_state(target, idle_days=..., app_name=...)` / `prune_user_state_sync(...)`

CLI commands (prefixed `[Deprecated]` in `--help` output):

```bash
sqlspec adk memory cleanup --days 30
sqlspec adk memory verify
```

## Adapter Caveats

- All 27 adapter families ship session/event and memory stores (`<Adapter>ADKStore`, `<Adapter>ADKMemoryStore`; sync/async pairs on dual-mode adapters).
- **Spanner** ships concrete `SpannerSyncADKArtifactStore` / `SpannerAsyncADKArtifactStore` (with `USER_SCOPED_SESSION_ID`, hash sharding, and `ROW DELETION POLICY`), `SpannerADKConfig`, `SpannerADKRetentionConfig`, vector/FTS/hybrid RRF search, and optional memory graph DDL.
- **BigQuery** ships `BigQueryADKStore` strictly as an analytics-replica/telemetry replay path, never for live transactional agent state or memory stores.
- **Oracle** uses version-aware JSON storage (`JSON` 21c+, `BLOB IS JSON` 12c-20c, raw `BLOB` otherwise).
- See [storage.md](storage.md) for object-store artifact bytes and [migrations.md](migrations.md) for schema lifecycle.
