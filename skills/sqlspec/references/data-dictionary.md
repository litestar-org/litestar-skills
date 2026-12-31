# Data Dictionary

Use `driver.data_dictionary` for runtime schema introspection. Never infer lack of support from an empty list.

## Metadata Contract & Capability-First Usage

- `MetadataCapabilityProfile` / `MetadataCapability` distinguish `supported`, `gated`, `unsupported`, `unknown`, and `not_implemented`.
- `MetadataResult` wraps `get_objects()`, `get_table_details()`, and `get_dependencies()`. Check `result.capability.support` before reading `result.items`.
- Convenience list methods: `get_tables(driver, schema=None)`, `get_columns(driver, table=None, schema=None)`, `get_indexes(driver, table=None, schema=None)`, `get_foreign_keys(driver, table=None, schema=None)`.
- `ObjectIdentity` models catalog, schema, name, type, dialect, quoting, and source.

```python
async with config.provide_session() as db:
    profile = await db.data_dictionary.get_metadata_capabilities(db)
    if profile.get("tables").support != "supported":
        return
    result = await db.data_dictionary.get_table_details(db, "orders", schema="public")
    if result.capability.support == "supported":
        for item in result.items:
            ...
```

Sync drivers expose the same API without `await`.

## DDL & Dependency Ordering

`get_ddl()` returns `DDLResult` (status, fidelity, warnings, dependency edges); `get_schema_ddl()` returns a `MetadataResult` of `DDLResult`. Review `lossy`, `partial`, or `transport_fallback` fidelity before replay.

```python
from sqlspec.data_dictionary import sort_ddl_results

schema_result = await db.data_dictionary.get_schema_ddl(db, schema="public")
if schema_result.capability.support == "supported":
    ordered = sort_ddl_results(schema_result.items, order="create")
```

`order="drop"` reverses order and raises `DependencyCycleError` on cycles.

## System Metadata

Check `get_system_metadata_capabilities(db)` before calling `get_system_metadata(db, SystemMetadataRequest(...))` (operational metadata may expose SQL text, users, billing, or licensed diagnostics). Keep redaction enabled unless explicitly authorized.

## Adapter Boundaries & Caches

- Unqualified table lookups matching multiple schemas raise `AmbiguousIdentifierError`.
- `get_dialect_config(dialect)` exposes `supports_vectors` via `get_feature_flag()` / `get_feature_version()`.
- **ADBC**: metadata may be a transport fallback. **BigQuery**: operational metadata can be region-scoped/billed. **Oracle**: diagnostics may require privileges. **Arrow ODBC**: no portable Python ODBC catalog bridge.
- **Spanner**: `SpannerSyncDataDictionary` / `SpannerAsyncDataDictionary` accept `mode="googlesql"` or `"postgresql"` (`property_graphs`, `change_streams`, `sequences`, `ddl`, `system`).
- Server-version and capability probes are cached per config/pool; do not add a duplicate global cache.

## Additive Schema Reconciliation

```python
from sqlspec.migrations import SchemaTarget, ensure_schema_async

target = SchemaTarget.from_ddl(
    "widgets",
    "CREATE TABLE widgets (id INTEGER PRIMARY KEY, label VARCHAR(50))",
    dialect="sqlite",
)
result = await ensure_schema_async(db, [target], manage_schema=True, create_schema=True)
```

Creates missing tables and adds missing columns only. Renames, drops, and incompatible type changes require explicit migrations (see [migrations.md](migrations.md)). The query builder never consults live metadata automatically.
