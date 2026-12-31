# Native Migrations

- [CLI Commands](#cli-commands)
- [Migration File Formats](#migration-file-formats)
- [Version Tracking & Checksums (`0.78.0`)](#version-tracking--checksums-0780)
- [Extension & External Package Migrations](#extension--external-package-migrations)
- [Litestar Plugin & Pitfalls](#litestar-plugin--pitfalls)

SQLSpec ships a native migration runner keyed by UTC timestamp versions (`YYYYMMDDHHmmss`) with a `ddl_migrations` tracking table — no Alembic dependency.

## CLI Commands

Run via `sqlspec <cmd>` (or `litestar db <cmd>` when `SQLSpecPlugin` is wired). Global flags: `--bind-key`, `--include`, `--exclude`, `--no-auto-sync`, `--use-logger`, `--summary`.

| Command | Purpose |
| --- | --- |
| `init [dir]` | Scaffold migrations directory |
| `create-migration -m "msg"` | Generate timestamped migration file |
| `upgrade [rev]` | Apply pending migrations (`--dry-run`, `--no-verify-checksums`) |
| `downgrade [rev]` | Revert to target revision (`--no-verify-checksums`) |
| `verify` | Check applied checksums vs disk or Git ref (`--strict`, `--fail-on-pending`, `--against-ref <ref>`, `--json`) |
| `show-current-revision` | Print applied head version |
| `stamp <rev>` | Mark DB at revision without running SQL |
| `fix` | Convert timestamps to sequential (`--accept-checksums`, `--versions`; bare `fix -y` refuses drift overwrite) |
| `squash START:END -m "msg"` | Collapse range (`--canonical` folds DDL via `MigrationSquasher.fold_canonical_ddl`) |
| `dump-schema` | Introspect live schema into canonical `CreateTable` / `CreateIndex` DDL |
| `show-config` | List configs with migrations enabled |

## Migration File Formats

SQL (`{version}_{description}.sql`, parsed via `SQLFileLoader`):

```sql
-- name: migrate-20251011120000-up
CREATE TABLE orders (
    id BIGINT PRIMARY KEY,
    customer_id BIGINT NOT NULL,
    total NUMERIC(12, 2) NOT NULL,
    placed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- name: migrate-20251011120000-down
DROP TABLE orders;
```

Python (receives `MigrationContext` with `context.config` and `context.extension_config`):

```python
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlspec.migrations.context import MigrationContext

__all__ = ("down", "up")


async def up(context: "MigrationContext | None" = None) -> list[str]:
    return ["CREATE TABLE orders (id BIGINT PRIMARY KEY)"]


async def down(context: "MigrationContext | None" = None) -> list[str]:
    return ["DROP TABLE orders"]
```

## Version Tracking & Checksums (`0.78.0`)

- Tracking table defaults to `ddl_migrations` (`migration_config["version_table_name"]` accepts schema-qualified and quoted names like `"app_schema"."DdlMigrations"`).
- Content-only SHA-256 checksums cover both `up` and `down` (comments/whitespace ignored; legacy raw SHA-256 and pre-`0.67` MD5 remain readable).
- `upgrade()` and `downgrade()` verify checksums by default (`verify_checksums=False`, `--no-verify-checksums`, or `SQLSPEC_MIGRATIONS_VERIFY_CHECKSUMS`).
- **`0.78.0`**: `SyncMigrationCommands.verify()` and `AsyncMigrationCommands.verify()` stay read-only on legacy checksums or older tracking tables (re-recording happens in `upgrade()`, `downgrade()`, and `fix()`).
- Squash reconciliation passes `self._context_dialect()` so same-version checks match `verify()` on dialect-specific SQL (`0.78.0`).
- Re-accept drift explicitly with `sqlspec fix --accept-checksums` (optional `--versions`).
- `sqlspec.migrations.checksum` exports `AuditDirection`, `ChecksumFormat`, `ChecksumMatch`, `DriftSection`, `MigrationChecksums`, `canonicalize_sql_sections`, `canonicalize_python_sections`, `match_migration_checksums`; `sqlspec.migrations.utils.read_git_ref_migration_files(migrations_path, git_ref)` reads a Git ref for CI drift checks.
- `AsyncMigrationTracker` / `SyncMigrationTracker` (`include_down_checksum=True` default) expose `ensure_tracking_table()`, `record_migration(..., down_checksum=None, commit=True, replaces=None)`, `update_checksum(..., down_checksum=None)`, `get_current_version()`, `get_applied_migrations()`.
- `MigrationVersion` orders legacy `0001` sequential versions before UTC timestamps.

## Extension & External Package Migrations

Opt in via `migration_config["include_extensions"]` (`"litestar"`, `"events"`, deprecated `"adk"`). External packages (e.g. `litestar-queues`) register via `add_extension_migrations` or `extension_config["<ext>"]["migrations_path"]` (path or `package.module:subdir`). Default mode is additive reconciliation (`migration_mode="reconcile"`); opt into `"versioned"` as needed.

```python
config = AsyncpgConfig(
    connection_config={"dsn": "postgresql://localhost/app"},
    migration_config={
        "script_location": "migrations",
        "include_extensions": ["litestar", "events"],
        "strict_ordering": True,
        "transactional": True,
    },
    extension_config={"litestar": {"session_table": "litestar_session"}, "events": {"backend": "notify"}},
)
```

Adapter trackers handle dialect DDL automatically (e.g. `DatabricksSyncMigrationTracker.catalog_schema_name()`, `Db2*`/`Pydrda*` trackers, Oracle version-aware JSON).

## Litestar Plugin & Pitfalls

- **Never mix Alembic and SQLSpec migrations** on one database (split-brain `alembic_version` vs `ddl_migrations`). Migrate by translating revisions and running `sqlspec stamp <version>`.
- **Non-transactional DDL**: MySQL, Oracle, BigQuery, Spanner, Snowflake, Databricks, CockroachDB, Sybase, SQL Anywhere, Teradata, ADBC, and Arrow ODBC set `supports_transactional_ddl=False`; keep migrations idempotent.
- **Extension tables missing**: ensure `include_extensions` lists the extension **and** `extension_config["<ext>"]` is configured.
- **Stale head after manual drops**: use `sqlspec stamp <rev>` only after reconciling the live schema.
- Programmatic exports in `sqlspec.migrations`: `AsyncMigrationCommands`, `SyncMigrationCommands`, `AsyncMigrationRunner`, `SyncMigrationRunner`, `MigrationSquasher`, `SchemaTarget`, `ensure_schema_sync`, `ensure_schema_async`.
