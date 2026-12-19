import ast
import asyncio
import importlib
import importlib.util
import inspect
import sys
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from types import ModuleType
from typing import Any, cast
from weakref import WeakKeyDictionary

import msgspec
import pytest
import sqlglot
import sqlspec as sqlspec_pkg
import sqlspec.dialects as dialects_pkg
import sqlspec.extensions.events as events_pkg
import sqlspec.storage as storage_pkg
import sqlspec.utils as utils_pkg
from google.adk.sessions.base_session_service import GetSessionConfig
from sqlspec import (
    SQL,
    LoggingConfig,
    ObservabilityConfig,
    RedactionConfig,
    ReplicaGroup,
    ReplicaSpec,
    SQLFileLoader,
    SQLSpec,
    StackResult,
    StatementStack,
    TelemetryConfig,
    TenantContext,
    create_statement_observer,
    default_statement_observer,
    nanoid,
    sql,
    uuid4,
    uuid6,
    uuid7,
)
from sqlspec.adapters.aiosqlite import (
    AiosqliteConfig,
    AiosqliteDriver,
    AiosqliteDriverFeatures,
)
from sqlspec.adapters.databricks import DatabricksConfig
from sqlspec.adapters.databricks.adk import DatabricksADKMemoryStore, DatabricksADKStore
from sqlspec.adapters.databricks.events import DatabricksEventQueueStore
from sqlspec.adapters.databricks.litestar import DatabricksStore
from sqlspec.adapters.databricks.migrations import DatabricksSyncMigrationTracker
from sqlspec.adapters.psycopg import PsycopgAsyncConfig
from sqlspec.adapters.snowflake import SnowflakeConfig, SnowflakeDriverFeatures
from sqlspec.adapters.snowflake.adk import SnowflakeADKMemoryStore, SnowflakeADKStore
from sqlspec.adapters.snowflake.core import escape_literal_percent as snowflake_escape_literal_percent
from sqlspec.adapters.sqlite import SqliteConfig, SqliteDriver, SqliteDriverFeatures
from sqlspec.adapters.teradata import TeradataConfig, TeradataDriverFeatures
from sqlspec.adapters.teradata.adk import TeradataADKMemoryStore, TeradataADKStore
from sqlspec.builder import CreateIndex, CreateTable, Merge, compile_table_ddl_results
from sqlspec.cli import add_migration_commands, get_sqlspec_group
from sqlspec.config import EventsConfig
from sqlspec.core import (
    CursorPagination,
    OffsetPagination,
    Pagination,
    ParameterStyle,
    StatementCacheHolder,
    StatementConfig,
)
from sqlspec.core import cache as sqlspec_cache
from sqlspec.core.cache import clear_all_caches
from sqlspec.core.config_runtime import (
    build_postgres_extension_probe_names,
    is_postgres_extension_active,
    resolve_postgres_extension_state,
)
from sqlspec.core.filters import (
    AnyCollectionFilter,
    BooleanFilter,
    ChoicesFilter,
    CursorFilter,
    CursorKey,
    LimitOffsetFilter,
    NotAnyCollectionFilter,
    NotInSearchFilter,
    OnBeforeAfterFilter,
    OrderByFilter,
    SearchFilter,
    normalize_cursor_keys,
)
from sqlspec.core.parameters import ParameterValidator
from sqlspec.core.result import ArrowResult, SQLResult
from sqlspec.core.statement import ProcessedState
from sqlspec.data_dictionary import get_dialect_config
from sqlspec.dialects import DB2
from sqlspec.dialects.db2 import DB2Tokenizer
from sqlspec.dialects.postgres import ParadeDB, PGTextSearch, PGVector
from sqlspec.dialects.spanner import (
    ApproxCosineDistance,
    CosineDistance,
    DotProduct,
    EuclideanDistance,
    GetNextSequenceValue,
    Score,
    ScoreNgrams,
    Search,
    SearchSubstring,
    Snippet,
    Spangres,
    Spanner,
    SpannerGraphTable,
    SpannerPropertyGraph,
    TokenizeFulltext,
    TokenizeNgrams,
    TokenizeSubstring,
    approx_cosine_distance,
    cosine_distance,
    dot_product,
    euclidean_distance,
    get_next_sequence_value,
    graph_table,
    score,
    score_ngrams,
    search,
    search_substring,
    snippet,
    tokenize_fulltext,
    tokenize_ngrams,
    tokenize_substring,
)
from sqlspec.dialects.sybase import SQLAnywhere, Sybase
from sqlspec.driver import SyncDriverAdapterBase
from sqlspec.exceptions import (
    AmbiguousIdentifierError,
    FileExistsInStorageError,
    ImproperConfigurationError,
    SQLBuilderError,
    SQLParsingError,
)
from sqlspec.extensions.adk import (
    PruneReport,
    SQLSpecArtifactService,
    SQLSpecMemoryService,
    SQLSpecSessionService,
    SQLSpecSyncMemoryService,
    prune_artifacts,
    prune_events,
    prune_memory,
    prune_sessions,
    prune_user_state,
)
from sqlspec.extensions.adk.memory.store import BaseSyncADKMemoryStore
from sqlspec.extensions.adk.store import BaseSyncADKStore
from sqlspec.extensions.events import (
    AsyncEventChannel,
    EventRuntimeHints,
    SyncEventChannel,
    claim_verified,
    lock_clause,
    row_limit_clause,
    select_limit_prefix,
)
from sqlspec.extensions.events._store import BaseEventQueueStore
from sqlspec.extensions.litestar import SQLSpecPlugin
from sqlspec.extensions.litestar.channels import SQLSpecChannelsBackend
from sqlspec.extensions.litestar.providers import (
    ChoiceField,
    FieldNameType,
    FilterConfig,
    create_filter_dependencies,
)
from sqlspec.extensions.litestar.store import BaseSQLSpecStore
from sqlspec.extensions.starlette import SQLSpecTransactionMiddleware
from sqlspec.loader import SlotDeclaration
from sqlspec.migrations.checksum import (
    AuditDirection,
    ChecksumFormat,
    ChecksumMatch,
    DriftSection,
    MigrationChecksums,
    canonicalize_python_sections,
    canonicalize_sql_sections,
    match_migration_checksums,
)
from sqlspec.migrations.commands import AsyncMigrationCommands, SyncMigrationCommands
from sqlspec.migrations.tracker import AsyncMigrationTracker, SyncMigrationTracker
from sqlspec.migrations.utils import read_git_ref_migration_files
from sqlspec.service import SQLSpecAsyncService, SQLSpecSyncService
from sqlspec.storage import (
    AsyncStoragePipeline,
    ResolvedStorageTarget,
    StorageBridgeJob,
    StorageCapabilities,
    StorageDestination,
    StorageFormat,
    StorageRegistry,
    StorageTelemetry,
    SyncStoragePipeline,
    resolve_storage_path,
    storage_registry,
)
from sqlspec.utils.adapters import resolve_adapter_name, resolve_extension_store_class
from sqlspec.utils.config_tools import (
    normalize_connection_config,
    parse_mysql_dsn,
    parse_odbc_connection_string,
)
from sqlspec.utils.env import get_env, get_env_with_aliases, is_env_set
from sqlspec.utils.fixtures import (
    export_table_fixtures_async,
    export_table_fixtures_sync,
    load_table_fixtures_async,
    load_table_fixtures_sync,
)
from sqlspec.utils.schema import (
    to_schema,
    try_hydrate_tuple_row,
    try_hydrate_tuple_row_to_msgspec,
    try_hydrate_tuple_rows,
    try_hydrate_tuple_rows_to_msgspec,
)

HAS_DB2 = importlib.util.find_spec("ibm_db") is not None

HAS_SPANNER = (
    importlib.util.find_spec("google.cloud.spanner_admin_database_v1") is not None
    and importlib.util.find_spec("google.cloud.spanner_v1") is not None
)

HAS_ADBC = (
    importlib.util.find_spec("adbc_driver_manager") is not None
    and importlib.util.find_spec("adbc_driver_manager.dbapi") is not None
)


@dataclass
class UserRow:
    id: int
    name: str


def test_sqlspec_067_contract() -> None:
    """Validate sqlspec 0.76.2 core contracts and exported API surface."""
    assert version("sqlspec") == "0.76.2"

    assert "sqlspec" in inspect.signature(SQLSpecPlugin).parameters
    spec = SQLSpec()
    plugin = SQLSpecPlugin(spec)
    assert plugin is not None

    assert callable(sql.select)
    assert callable(sql.insert)
    assert callable(sql.update)
    assert callable(sql.delete)
    assert callable(sql.merge)
    assert callable(sql.upsert)
    assert callable(sql.explain)
    assert callable(sql.create_table)
    assert callable(sql.alter_table)
    assert callable(sql.drop_table)
    assert callable(sql.copy)
    assert callable(sql.copy_from)
    assert callable(sql.copy_to)
    assert callable(sql.case)
    assert callable(sql.column)
    assert callable(sql.to_literal)

    assert hasattr(sql, "row_number_")
    assert hasattr(sql, "rank_")
    assert hasattr(sql, "dense_rank_")
    assert hasattr(sql, "count_over_")
    assert hasattr(sql, "sum_over_")
    assert hasattr(sql, "avg_over_")
    assert hasattr(sql, "min_over_")
    assert hasattr(sql, "max_over_")
    assert hasattr(sql, "lag_")
    assert hasattr(sql, "lead_")
    assert hasattr(sql, "inner_join_")
    assert hasattr(sql, "left_join_")
    assert hasattr(sql, "right_join_")
    assert hasattr(sql, "full_join_")
    assert hasattr(sql, "cross_join_")
    assert hasattr(sql, "lateral_join_")
    assert hasattr(sql, "left_lateral_join_")
    assert hasattr(sql, "cross_lateral_join_")

    assert callable(uuid4)
    assert callable(uuid6)
    assert callable(uuid7)
    assert callable(nanoid)

    loader = SQLFileLoader()
    loader.add_named_sql("test-query", "SELECT 1")
    assert loader.has_query("test-query")
    assert loader.get_sql("test-query").sql.strip() == "SELECT 1"

    commands = add_migration_commands(get_sqlspec_group()).commands
    assert "create-migration" in commands
    assert "upgrade" in commands
    assert "downgrade" in commands
    assert "show-current-revision" in commands
    assert "stamp" in commands
    assert "init" in commands
    assert "fix" in commands
    assert "squash" in commands
    assert "show-config" in commands
    assert "adk" in commands
    assert "database" not in commands

    obs = ObservabilityConfig(
        logging=LoggingConfig(include_sql_hash=True),
        telemetry=TelemetryConfig(enable_spans=False),
        redaction=RedactionConfig(mask_parameters=True),
    )
    assert obs.logging is not None
    assert obs.logging.include_sql_hash is True
    assert callable(create_statement_observer)
    assert callable(default_statement_observer)

    assert issubclass(SQLSpecSessionService, object)
    assert issubclass(SQLSpecMemoryService, object)
    assert issubclass(SQLSpecSyncMemoryService, object)
    assert issubclass(SQLSpecArtifactService, object)
    assert callable(prune_sessions)
    assert callable(prune_memory)
    assert callable(prune_events)
    assert callable(prune_artifacts)
    assert callable(prune_user_state)

    assert issubclass(SQLSpecAsyncService, object)
    assert issubclass(SQLSpecSyncService, object)
    assert issubclass(OffsetPagination, object)
    assert issubclass(CursorPagination, object)
    assert Pagination is not None
    assert issubclass(LimitOffsetFilter, object)
    assert issubclass(CursorFilter, object)
    assert issubclass(CursorKey, object)
    assert issubclass(OrderByFilter, object)
    assert issubclass(SearchFilter, object)
    assert issubclass(NotInSearchFilter, object)
    assert issubclass(OnBeforeAfterFilter, object)
    assert issubclass(AnyCollectionFilter, object)
    assert issubclass(NotAnyCollectionFilter, object)
    assert issubclass(BooleanFilter, object)
    assert issubclass(ChoicesFilter, object)
    assert callable(normalize_cursor_keys)

    assert isinstance(storage_registry, StorageRegistry)
    assert issubclass(AsyncStoragePipeline, object)
    assert issubclass(SyncStoragePipeline, object)
    assert issubclass(StorageCapabilities, object)
    assert issubclass(ResolvedStorageTarget, object)
    assert issubclass(StorageBridgeJob, object)
    assert issubclass(StorageTelemetry, object)
    assert StorageDestination is not None
    assert StorageFormat is not None
    assert callable(resolve_storage_path)


def test_sqlspec_065_loader_fragments_includes_and_slots_contract(tmp_path: Path) -> None:
    """Verify SQLFileLoader fragments, includes, and dynamic slots in 0.65.0."""
    loader = SQLFileLoader()
    loader.add_fragment("active_predicate", "is_active = TRUE")
    assert loader.has_fragment("active_predicate")
    assert "active_predicate" in loader.list_fragments()
    assert loader.get_fragment_text("active_predicate") == "is_active = TRUE"

    sql_content = """
-- fragment: tenant_scope
tenant_id = :tenant_id

-- name: list_users
-- slot: extra_where = 1=1
-- slot: order_clause = created_at DESC
SELECT id, email
FROM users
WHERE /* include: active_predicate */
  AND /* include: tenant_scope */
  AND /* slot: extra_where */
ORDER BY /* slot: order_clause */
"""
    resolved_tmp = tmp_path.resolve()
    registry_any: Any = storage_registry
    instances: dict[Any, Any] = registry_any._instances
    instances[resolved_tmp.as_uri()] = storage_registry.get(resolved_tmp, backend="local")
    sql_file = resolved_tmp / "queries.sql"
    sql_file.write_text(sql_content, encoding="utf-8")
    loader.load_sql(sql_file)
    slots = loader.get_query_slots("list_users")
    assert len(slots) == 2
    assert all(isinstance(slot, SlotDeclaration) for slot in slots)

    default_stmt = loader.get_sql("list_users")
    assert "is_active = TRUE" in default_stmt.sql
    assert "tenant_id = :tenant_id" in default_stmt.sql
    assert "1=1" in default_stmt.sql
    assert "created_at DESC" in default_stmt.sql

    overridden_stmt = loader.get_sql(
        "list_users",
        extra_where=SQL("role = :role", {"role": "admin"}),
        order_clause="email ASC",
    )
    assert "email ASC" in overridden_stmt.sql


def test_sqlspec_065_config_backed_service_and_cursor_pagination_contract() -> None:
    """Verify config-backed SQLSpecSyncService, savepoints, and cursor pagination."""

    class UserService(SQLSpecSyncService[SqliteDriver]):
        __slots__ = ("custom_tag",)

        def __init__(self, config: SqliteConfig, loader: SQLFileLoader) -> None:
            super().__init__(config=config, loader=loader)
            self.custom_tag = "users"

    config = SQLSpec().add_config(SqliteConfig(connection_config={"database": ":memory:"}))
    loader = SQLFileLoader()
    loader.add_named_sql("select_users", "SELECT id, name FROM users")
    service = UserService(config=config, loader=loader)
    assert service.custom_tag == "users"

    with service.begin_transaction() as tx:
        tx.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)")
        tx.execute("INSERT INTO users (id, name) VALUES (1, 'Ada'), (2, 'Grace'), (3, 'Lin')")
        with service.begin_transaction() as nested_tx:
            nested_tx.execute("INSERT INTO users (id, name) VALUES (4, 'Temp')")
            assert nested_tx is tx

    page1 = service.paginate_cursor(
        "SELECT id, name FROM users",
        CursorFilter(keys=(CursorKey("id"),), limit=2),
        schema_type=UserRow,
    )
    assert isinstance(page1, CursorPagination)
    assert len(page1.items) == 2
    assert page1.has_next is True
    assert page1.has_previous is False
    assert page1.next_cursor is not None

    page2 = service.paginate(
        "SELECT id, name FROM users",
        CursorFilter(keys=(CursorKey("id"),), limit=2, cursor=page1.next_cursor),
        schema_type=UserRow,
    )
    assert isinstance(page2, CursorPagination)
    assert len(page2.items) == 2
    assert page2.has_next is False


def test_sqlspec_065_filter_dependencies_contract() -> None:
    """Verify Litestar filter dependencies support cursor pagination and extended filters."""
    offset_config = cast(
        "FilterConfig",
        {
            "id_filter": int,
            "created_at": True,
            "updated_at": True,
            "pagination_type": "limit_offset",
            "pagination_size": 25,
            "pagination_max_size": 100,
            "search": "name,email",
            "not_in_fields": [FieldNameType(name="status", type_hint=str)],
            "boolean_fields": {"is_active", "is_verified"},
            "choice_fields": [ChoiceField(name="tier", choices=("free", "pro", "enterprise"))],
            "sort_field": {"created_at", "id"},
            "sort_order": "desc",
            "sort_field_aliases": {"created": "created_at", "id": "id"},
        },
    )
    offset_deps = create_filter_dependencies(offset_config)
    assert "limit_offset_filter" in offset_deps
    assert "filters" in offset_deps
    assert "is_active_boolean_filter" in offset_deps
    assert "tier_choices_filter" in offset_deps

    cursor_config = cast(
        "FilterConfig",
        {
            "pagination_type": "cursor",
            "pagination_size": 25,
            "pagination_max_size": 100,
            "pagination_cursor_keys": (CursorKey("created_at", sort_order="desc"), "id"),
            "pagination_cursor_secret": "test-cursor-secret",
            "search": "name,email",
        },
    )
    cursor_deps = create_filter_dependencies(cursor_config)
    assert "cursor_filter" in cursor_deps
    assert "filters" in cursor_deps


def test_sqlspec_065_query_builder_and_dialect_contract() -> None:
    """Verify UPDATE FROM, DML CTE preservation, MySQL/Db2 upsert, DDL, and NULLS ordering."""
    cte_update = (
        sql.update("accounts")
        .with_cte("stale_ids", sql.select("id").from_("accounts").where_eq("active", False))
        .set(status="archived")
        .from_("stale_ids")
        .where("accounts.id = stale_ids.id")
    )
    rendered_update = cte_update.build(dialect="postgres").sql
    assert "WITH" in rendered_update
    assert "FROM" in rendered_update

    mysql_insert = (
        sql.insert("metrics", dialect="mysql")
        .columns("metric_key", "total")
        .values("requests", 1)
        .on_duplicate_key_update(total=2)
    )
    assert "ON DUPLICATE KEY UPDATE" in mysql_insert.build(dialect="mysql").sql
    assert isinstance(sql.upsert("metrics", dialect="mysql"), type(mysql_insert))

    ddl = (
        sql.create_table("audit_events", dialect="postgres")
        .if_not_exists()
        .column("id", "UUID", primary_key=True)
        .column("created_at", "TIMESTAMPTZ", not_null=True, default="NOW()")
    )
    assert "CREATE TABLE IF NOT EXISTS" in ddl.build().sql

    quoted_ddl = (
        sql.create_table('"app_schema"."AuditEvents"', dialect="postgres")
        .if_not_exists()
        .column('"EventId"', "UUID", primary_key=True)
    )
    assert '"app_schema"."AuditEvents"' in quoted_ddl.build(dialect="postgres").sql

    ordered = sql.select("id").from_("users").order_by(sql.column("last_login_at").desc(nulls="last"))
    assert "NULLS LAST" in ordered.build(dialect="postgres").sql

    order_filter = OrderByFilter(field_name="last_login_at", sort_order="desc", nulls="last")
    filtered = order_filter.append_to_statement(sql.select("id", dialect="postgres").from_("users").to_statement())
    assert order_filter.nulls == "last"
    assert "NULLS LAST" in filtered.compile()[0]


def _load_db2_adapter() -> Any:
    """Import Db2 adapter package when ibm_db is installed."""
    return importlib.import_module("sqlspec.adapters.db2")


@pytest.mark.skipif(not HAS_DB2, reason="ibm_db not installed")
def test_sqlspec_065_db2_adapter_and_dialect_contract() -> None:
    """Verify IBM Db2 sync/async adapters, extension stores, and DB2 SQLGlot dialect."""
    db2 = _load_db2_adapter()
    for cls_name in (
        "Db2SyncConfig",
        "Db2SyncDriver",
        "Db2AsyncConfig",
        "Db2AsyncDriver",
        "Db2SyncDataDictionary",
        "Db2AsyncDataDictionary",
        "Db2VersionInfo",
    ):
        assert isinstance(getattr(db2, cls_name), type)
    assert issubclass(DB2, object)
    assert issubclass(DB2Tokenizer, object)
    assert db2.Db2ConnectionParams is not None
    assert db2.Db2PoolParams is not None
    assert db2.Db2AsyncPoolParams is not None
    assert db2.Db2DriverFeatures is not None
    assert callable(db2.build_connection_config)

    sync_cfg: Any = db2.Db2SyncConfig(
        connection_config={
            "database": "testdb",
            "hostname": "localhost",
            "port": 50000,
            "user": "db2inst1",
            "password": "secret",
        }
    )
    assert sync_cfg.driver_type is db2.Db2SyncDriver
    assert sync_cfg.supports_transactional_ddl is True
    assert sync_cfg.supports_native_arrow_export is False
    assert sync_cfg.supports_native_arrow_import is False
    assert hasattr(db2.Db2SyncDriver, "select_to_arrow")
    assert hasattr(db2.Db2SyncDriver, "load_from_arrow")

    async_cfg: Any = db2.Db2AsyncConfig(connection_config={"dsn": "DATABASE=testdb;HOSTNAME=localhost;PORT=50000;"})
    assert async_cfg.driver_type is db2.Db2AsyncDriver

    db2_upsert = sql.upsert("products", dialect="db2")
    assert isinstance(db2_upsert, Merge)
    db2_merge = (
        db2_upsert.using([{"id": 1, "name": "Widget"}], alias="src")
        .on("products.id = src.id")
        .when_matched_then_update(name="src.name")
        .when_not_matched_then_insert(id="src.id", name="src.name")
    )
    rendered_upsert = db2_merge.build(dialect="db2").sql
    assert "MERGE INTO" in rendered_upsert
    assert "SYSIBM.SYSDUMMY1" in rendered_upsert

    db2_lock_select = sql.select("id", dialect="db2").from_("jobs").limit(5).for_update(skip_locked=True)
    rendered_lock = db2_lock_select.build(dialect="db2").sql
    assert "FETCH FIRST 5 ROWS ONLY" in rendered_lock
    assert "WITH RS USE AND KEEP UPDATE LOCKS SKIP LOCKED DATA" in rendered_lock


def test_sqlspec_065_sqlite_and_migration_tracker_contract() -> None:
    """Verify SQLite/AioSQLite driver surface and quoted migration tracker identifiers."""
    assert not hasattr(SqliteDriver, "backup")
    assert not hasattr(SqliteDriver, "run_in_transaction")
    assert not hasattr(SqliteConfig, "backup")
    assert not hasattr(SqliteConfig, "run_in_transaction")
    assert not hasattr(AiosqliteDriver, "backup")
    assert not hasattr(AiosqliteDriver, "run_in_transaction")
    assert not hasattr(AiosqliteConfig, "backup")
    assert not hasattr(AiosqliteConfig, "run_in_transaction")

    assert hasattr(SqliteDriver, "load_from_arrow")
    assert hasattr(AiosqliteDriver, "load_from_arrow")

    assert ReplicaGroup is not None
    assert ReplicaSpec is not None
    assert TenantContext is not None
    assert SQLSpecTransactionMiddleware is not None
    assert FileExistsInStorageError is not None
    assert AmbiguousIdentifierError is not None
    assert callable(sql.func)
    assert callable(sql.col)
    assert callable(sql.var)
    assert {"enable_custom_adapters", "custom_window_functions", "default_transaction_mode"}.issubset(
        SqliteDriverFeatures.__annotations__
    )
    assert {"enable_custom_adapters", "custom_window_functions", "default_transaction_mode"}.issubset(
        AiosqliteDriverFeatures.__annotations__
    )

    sync_tracker = SyncMigrationTracker(version_table_name='"app_schema"."DdlMigrations"')
    assert sync_tracker.version_table_schema == "app_schema"
    assert sync_tracker.version_table_name == "DdlMigrations"
    assert sync_tracker.version_table == '"app_schema"."DdlMigrations"'

    async_tracker = AsyncMigrationTracker(version_table_name="app_schema.ddl_migrations")
    assert async_tracker.version_table_schema == "app_schema"
    assert async_tracker.version_table_name == "ddl_migrations"


def test_sqlspec_065_fixtures_roundtrip_and_upsert_contract(tmp_path: Path) -> None:
    """Verify 0.65.0 fixture loader options, bare-string conflict_keys, and JSON string preservation."""
    load_params = inspect.signature(load_table_fixtures_sync).parameters
    export_params = inspect.signature(export_table_fixtures_sync).parameters
    assert {
        "tables",
        "table_order",
        "conflict_keys",
        "batch_size",
        "resync_sequences",
        "ignore_unknown_columns",
        "exclude_update_columns",
    }.issubset(load_params)
    assert {"tables", "compress", "jsonl"}.issubset(export_params)
    assert "file_format" not in export_params

    dd_sql_dir = (
        Path(inspect.getfile(SqliteDriver)).resolve().parents[2] / "data_dictionary" / "dialects" / "sqlite" / "sql"
    )
    registry_any: Any = storage_registry
    instances: dict[Any, Any] = registry_any._instances
    for directory in (tmp_path.resolve(), dd_sql_dir):
        uri = directory.as_uri()
        instances[uri] = storage_registry.get(directory, backend="local")

    config = SQLSpec().add_config(SqliteConfig(connection_config={"database": ":memory:"}))
    with config.provide_session() as session:
        session.execute("CREATE TABLE roles (slug TEXT PRIMARY KEY, label TEXT, created_at TEXT)")
        session.execute(
            "INSERT INTO roles (slug, label, created_at) VALUES (?, ?, ?), (?, ?, ?)",
            ("admin", "true", "2026-01-01", "viewer", "[1]", "2026-01-01"),
        )

        exported = export_table_fixtures_sync(
            session,
            tmp_path,
            tables=["roles"],
            compress=False,
            jsonl=True,
        )
        assert "roles" in exported

        fixture_file = tmp_path / "roles.jsonl"
        fixture_file.write_text(
            '{"slug": "admin", "label": "true", "created_at": "2099-01-01", "retired_col": "ignored"}\n'
            '{"slug": "editor", "label": "[1]"}\n',
            encoding="utf-8",
        )

        counts = load_table_fixtures_sync(
            session,
            tmp_path,
            tables=["roles"],
            table_order=["nonexistent_table", "roles"],
            conflict_keys={"roles": "slug"},
            ignore_unknown_columns=True,
            exclude_update_columns=["created_at"],
        )
        assert counts == {"roles": 2}

        rows = session.select("SELECT slug, label, created_at FROM roles ORDER BY slug")
        assert rows == [
            {"slug": "admin", "label": "true", "created_at": "2026-01-01"},
            {"slug": "editor", "label": "[1]", "created_at": None},
            {"slug": "viewer", "label": "[1]", "created_at": "2026-01-01"},
        ]


def test_sqlspec_065_postgres_extensions_and_utilities_contract() -> None:
    """Verify Postgres extension probing, dialects, config normalization, events, and fixtures."""
    assert issubclass(PGVector, object)
    assert issubclass(ParadeDB, object)
    assert issubclass(PGTextSearch, object)

    features: dict[str, Any] = {
        "enable_pgvector": True,
        "enable_paradedb": False,
        "enable_pg_textsearch": True,
    }
    probes = build_postgres_extension_probe_names(
        {
            "enable_pgvector": True,
            "enable_paradedb": True,
            "enable_pg_textsearch": True,
        }
    )
    assert {"vector", "pg_search", "pg_textsearch"}.issubset(set(probes))

    promoted_config, pgvector_ok, paradedb_ok = resolve_postgres_extension_state(
        StatementConfig(dialect="postgres"),
        features,
        detected_extensions={"vector", "pg_textsearch"},
    )
    assert promoted_config.dialect == "pg_textsearch"
    assert pgvector_ok is True
    assert paradedb_ok is False
    assert is_postgres_extension_active(features, "pg_textsearch") is True

    normalized = normalize_connection_config(
        {"host": "localhost", "extra": {"port": 5432}},
    )
    assert normalized == {"host": "localhost", "port": 5432}
    assert callable(parse_mysql_dsn)
    assert callable(parse_odbc_connection_string)

    assert callable(claim_verified)
    assert callable(lock_clause)
    assert callable(row_limit_clause)
    assert callable(select_limit_prefix)
    assert issubclass(SQLSpecChannelsBackend, object)

    assert callable(get_env)
    assert callable(get_env_with_aliases)
    assert callable(is_env_set)
    assert callable(load_table_fixtures_sync)
    assert callable(load_table_fixtures_async)
    assert callable(export_table_fixtures_sync)
    assert callable(export_table_fixtures_async)
    assert hasattr(SqliteDriver, "select_to_storage")
    assert hasattr(SqliteDriver, "transaction")


def test_sqlspec_065_statement_stack_execution_contract() -> None:
    """Verify immutable stack construction and ordered SQLite execution."""
    config = SQLSpec().add_config(SqliteConfig(connection_config={"database": ":memory:"}))
    initial_stack = StatementStack()
    stack = (
        initial_stack.push_execute("CREATE TABLE users (name TEXT)")
        .push_execute_many("INSERT INTO users (name) VALUES (?)", [("Ada",), ("Lin",)])
        .push_execute("SELECT name FROM users ORDER BY name")
    )

    assert len(initial_stack) == 0
    assert len(stack.operations) == 3

    with config.provide_session() as session:
        results = session.execute_stack(stack)

    assert isinstance(results, tuple)
    assert len(results) == 3
    assert all(isinstance(result, StackResult) for result in results)
    query_result = results[-1].result
    assert isinstance(query_result, SQLResult)
    assert query_result.all() == [{"name": "Ada"}, {"name": "Lin"}]


def test_sqlspec_065_vector_expression_contract() -> None:
    """Verify vector distance is a column expression that can order a query."""
    distance = sql.column("embedding").vector_distance([0.1, 0.2, 0.3], metric="cosine")
    query = sql.select("id").from_("documents").where(distance < 0.3).order_by(distance.asc()).limit(10)

    assert "<=>" in query.build(dialect="postgres").sql


@pytest.mark.parametrize(
    ("helper", "valid_kwargs"),
    [
        (prune_sessions, {"target": object(), "idle_days": 30, "app_name": "app"}),
        (prune_events, {"target": object(), "older_than_days": 90, "app_name": "app"}),
        (prune_memory, {"target": object(), "older_than_days": 90, "app_name": "app", "scope": "user"}),
        (prune_artifacts, {"target": object(), "older_than_days": 90, "app_name": "app"}),
        (prune_user_state, {"target": object(), "idle_days": 180, "app_name": "app"}),
    ],
)
def test_sqlspec_065_adk_retention_contract(helper: Any, valid_kwargs: dict[str, Any]) -> None:
    """Verify the public retention helpers accept their documented keyword parameters under mypyc."""
    assert set(PruneReport.__annotations__) == {"deleted_count", "elapsed_ms", "table"}
    pending = helper(**valid_kwargs)
    if hasattr(pending, "close"):
        pending.close()
    with pytest.raises(TypeError):
        helper(target=object(), unsupported_option=1)


def test_sqlspec_065_adk_bounded_session_contract() -> None:
    """Verify bounded event reads and ordered session-list parameters."""
    config = GetSessionConfig(num_recent_events=200, after_timestamp=1_725_000_000.0)
    get_session_params = inspect.signature(SQLSpecSessionService.get_session).parameters
    list_sessions_params = inspect.signature(SQLSpecSessionService.list_sessions).parameters

    assert config.num_recent_events == 200
    assert config.after_timestamp == 1_725_000_000.0
    assert {"app_name", "user_id", "session_id", "config"}.issubset(get_session_params)
    assert {"app_name", "user_id", "order_by", "descending", "limit", "offset"}.issubset(list_sessions_params)


@pytest.mark.skipif(not HAS_SPANNER, reason="google-cloud-spanner not installed")
def test_sqlspec_067_spanner_async_adapter_and_stores_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Spanner sync/async adapters, data dictionaries, ADK/Litestar/Events stores, and runtime hints."""
    spanner_pkgs = _load_spanner_packages(monkeypatch)
    spanner_mod = spanner_pkgs["spanner"]
    spanner_dd = spanner_pkgs["data_dictionary"]
    spanner_adk = spanner_pkgs["adk"]
    spanner_artifact = spanner_pkgs["artifact_store"]
    spanner_litestar = spanner_pkgs["litestar"]
    spanner_events = spanner_pkgs["events"]

    for spanner_cls in (
        spanner_mod.SpannerSyncConfig,
        spanner_mod.SpannerAsyncConfig,
        spanner_mod.SpannerSyncDriver,
        spanner_mod.SpannerAsyncDriver,
        spanner_mod.SpannerSyncCursor,
        spanner_mod.SpannerAsyncCursor,
        spanner_mod.SpannerSyncExceptionHandler,
        spanner_mod.SpannerAsyncExceptionHandler,
        spanner_dd.SpannerSyncDataDictionary,
        spanner_dd.SpannerAsyncDataDictionary,
        spanner_adk.SpannerSyncADKStore,
        spanner_adk.SpannerAsyncADKStore,
        spanner_adk.SpannerSyncADKMemoryStore,
        spanner_adk.SpannerAsyncADKMemoryStore,
        spanner_adk.SpannerSyncADKArtifactStore,
        spanner_adk.SpannerAsyncADKArtifactStore,
        spanner_litestar.SpannerSyncStore,
        spanner_litestar.SpannerAsyncStore,
        spanner_events.SpannerSyncEventQueueStore,
        spanner_events.SpannerAsyncEventQueueStore,
    ):
        assert isinstance(spanner_cls, type)
    assert spanner_mod.SpannerSyncConnection is not None
    assert spanner_mod.SpannerAsyncConnection is not None
    assert spanner_mod.SpannerConnectionParams is not None
    assert spanner_mod.SpannerPoolParams is not None
    assert spanner_mod.SpannerDriverFeatures is not None

    assert spanner_dd.SpannerSyncDataDictionary(mode="googlesql") is not None
    assert spanner_dd.SpannerAsyncDataDictionary(mode="postgresql") is not None

    assert spanner_adk.SpannerADKConfig is not None
    assert spanner_adk.SpannerADKRetentionConfig is not None
    assert isinstance(spanner_artifact.USER_SCOPED_SESSION_ID, str)

    assert spanner_litestar.SpannerLitestarConfig is not None
    assert "shard_count" in EventsConfig.__annotations__

    sync_cfg = spanner_mod.SpannerSyncConfig(
        connection_config={"instance_id": "test-instance", "database_id": "test-db"},
        extension_config={"events": {"shard_count": 8, "retention_seconds": 86_400}},
    )
    async_cfg = spanner_mod.SpannerAsyncConfig(
        connection_config={"instance_id": "test-instance", "database_id": "test-db"},
        extension_config={"events": {"shard_count": 8, "retention_seconds": 86_400}},
    )
    assert sync_cfg.driver_type is spanner_mod.SpannerSyncDriver
    assert async_cfg.driver_type is spanner_mod.SpannerAsyncDriver
    assert sync_cfg.is_async is False
    assert async_cfg.is_async is True

    for cfg in (sync_cfg, async_cfg):
        assert hasattr(cfg, "provide_session")
        assert hasattr(cfg, "provide_write_session")
        assert hasattr(cfg, "provide_read_session")
        assert hasattr(cfg, "run_in_transaction")
        assert hasattr(cfg, "execute_partitioned_dml")
        hints = cfg.get_event_runtime_hints()
        assert isinstance(hints, EventRuntimeHints)
        assert hints.cleanup_on_ack is False
        assert hints.use_run_in_transaction is True

    for drv in (spanner_mod.SpannerSyncDriver, spanner_mod.SpannerAsyncDriver):
        assert hasattr(drv, "run_in_transaction")
        assert hasattr(drv, "execute_partitioned_dml")
        assert hasattr(drv, "write_insert")
        assert hasattr(drv, "write_upsert")
        assert hasattr(drv, "write_update")
        assert hasattr(drv, "write_delete")

    sync_event_store = spanner_events.SpannerSyncEventQueueStore(sync_cfg)
    async_event_store = spanner_events.SpannerAsyncEventQueueStore(async_cfg)
    for store in (sync_event_store, async_event_store):
        ddl_statements = store.create_statements()
        assert len(ddl_statements) == 2
        assert "FARM_FINGERPRINT(event_id)" in ddl_statements[0]
        assert "PRIMARY KEY (shard_id, event_id)" in ddl_statements[0]
        assert "ROW DELETION POLICY" in ddl_statements[0]
        assert "STORING" in ddl_statements[1]


def test_sqlspec_067_spanner_dialect_graph_vector_search_contract() -> None:
    """Verify Spanner and Spangres dialect Property Graph, Vector Index, and Search AST nodes and builders."""
    for cls in (
        Spanner,
        Spangres,
        SpannerPropertyGraph,
        SpannerGraphTable,
        ApproxCosineDistance,
        CosineDistance,
        DotProduct,
        EuclideanDistance,
        GetNextSequenceValue,
        Score,
        ScoreNgrams,
        Search,
        SearchSubstring,
        Snippet,
        TokenizeFulltext,
        TokenizeNgrams,
        TokenizeSubstring,
    ):
        assert issubclass(cls, object)

    for helper in (
        approx_cosine_distance,
        cosine_distance,
        dot_product,
        euclidean_distance,
        get_next_sequence_value,
        graph_table,
        score,
        score_ngrams,
        search,
        search_substring,
        snippet,
        tokenize_fulltext,
        tokenize_ngrams,
        tokenize_substring,
    ):
        assert callable(helper)

    graph_ddl = (
        "CREATE OR REPLACE PROPERTY GRAPH FinGraph "
        "NODE TABLES (Account, Person) "
        "EDGE TABLES (Transfers SOURCE KEY (from_id) REFERENCES Account (id) "
        "DESTINATION KEY (to_id) REFERENCES Account (id))"
    )
    parsed_graph = sqlglot.parse_one(graph_ddl, read="spanner")
    assert isinstance(parsed_graph.this, SpannerPropertyGraph)
    rendered_graph = parsed_graph.sql("spanner")
    assert "CREATE OR REPLACE PROPERTY GRAPH FinGraph" in rendered_graph
    assert "NODE TABLES" in rendered_graph
    assert "EDGE TABLES" in rendered_graph

    drop_graph = sqlglot.parse_one("DROP PROPERTY GRAPH IF EXISTS FinGraph", read="spanner")
    assert "DROP PROPERTY GRAPH IF EXISTS FinGraph" in drop_graph.sql("spanner")

    graph_query = (
        "SELECT id FROM GRAPH_TABLE(FinGraph MATCH (a:Account)-[t:Transfers]->(b:Account) COLUMNS (a.id AS id))"
    )
    parsed_query = sqlglot.parse_one(graph_query, read="spanner")
    assert parsed_query.find(SpannerGraphTable) is not None
    assert "GRAPH_TABLE" in parsed_query.sql("spanner")

    built_gt = graph_table(
        "FinGraph",
        "(a:Account)-[t:Transfers]->(b:Account)",
        ["a.id AS id"],
        where="a.id = @account_id",
    )
    assert isinstance(built_gt, SpannerGraphTable)
    assert "GRAPH_TABLE" in built_gt.sql("spanner")

    vec_idx = (
        "CREATE VECTOR INDEX IF NOT EXISTS idx_mem_vec "
        "ON adk_memory (embedding) STORING (content_text) "
        "WHERE embedding IS NOT NULL "
        "OPTIONS (distance_type = 'COSINE', tree_depth = 2)"
    )
    rendered_vec = sqlglot.transpile(vec_idx, read="spanner", write="spanner")[0]
    assert "CREATE VECTOR INDEX IF NOT EXISTS idx_mem_vec" in rendered_vec
    assert "STORING (content_text)" in rendered_vec

    assert (
        "DROP VECTOR INDEX idx_mem_vec"
        in sqlglot.transpile("DROP VECTOR INDEX idx_mem_vec", read="spanner", write="spanner")[0]
    )
    assert (
        "DROP SEARCH INDEX idx_mem_fts"
        in sqlglot.transpile("DROP SEARCH INDEX idx_mem_fts", read="spanner", write="spanner")[0]
    )


@pytest.mark.skipif(not HAS_ADBC, reason="adbc_driver_manager not installed")
def test_sqlspec_067_adbc_enterprise_and_gizmodata_drivers_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify ADBC driver resolution and parameter styles for Oracle, Db2, GizmoSQL, and Quack."""
    adbc_core = _load_adapter_core_module(monkeypatch, "adbc")

    assert adbc_core.resolve_driver_name("oracle", "oracle://localhost:1521/FREEPDB1") == (
        "adbc_driver_oracle.dbapi.connect"
    )
    assert adbc_core.resolve_driver_name_from_config({"uri": "oracle://localhost:1521/FREEPDB1"}) == (
        "adbc_driver_oracle.dbapi.connect"
    )
    assert adbc_core.resolve_dialect_from_driver_path("adbc_driver_oracle.dbapi.connect") == "oracle"
    assert adbc_core.resolve_dialect_from_config({"uri": "oracle://localhost:1521/FREEPDB1"}) == "oracle"
    oracle_stmt_cfg = adbc_core.get_statement_config("oracle")
    assert oracle_stmt_cfg.parameter_config.default_parameter_style == ParameterStyle.POSITIONAL_COLON

    assert adbc_core.resolve_driver_name("db2", "db2://localhost:50000/testdb") == ("adbc_driver_db2.dbapi.connect")
    assert adbc_core.resolve_driver_name_from_config({"uri": "db2://localhost:50000/testdb"}) == (
        "adbc_driver_db2.dbapi.connect"
    )
    assert adbc_core.resolve_dialect_from_driver_path("adbc_driver_db2.dbapi.connect") == "db2"
    assert adbc_core.resolve_dialect_from_config({"uri": "db2://localhost:50000/testdb"}) == "db2"
    db2_stmt_cfg = adbc_core.get_statement_config("db2")
    assert db2_stmt_cfg.parameter_config.default_parameter_style == ParameterStyle.QMARK

    gizmo_connect = adbc_core.resolve_driver_name("gizmosql", "gizmosql://localhost:31337")
    assert gizmo_connect in {"adbc_driver_gizmosql.dbapi.connect", "adbc_driver_flightsql.dbapi.connect"}
    assert adbc_core.resolve_dialect_from_config({"uri": "gizmosql://localhost:31337"}) == "duckdb"
    assert (
        adbc_core.resolve_dialect_from_config({"uri": "gizmosql://localhost:31337", "gizmosql_backend": "sqlite"})
        == "sqlite"
    )
    gizmo_cfg = adbc_core.build_connection_config(
        {"uri": "gizmosql://localhost:31337", "auth_type": "external", "tls_skip_verify": True}
    )
    assert gizmo_cfg["db_kwargs"]["adbc.gizmosql.auth_type"] == "external"

    assert adbc_core.resolve_driver_name("quack", "quack://localhost:8815") == "adbc_driver_quack.dbapi.connect"
    assert adbc_core.resolve_driver_name_from_config({"uri": "quack+tls://localhost:8815"}) == (
        "adbc_driver_quack.dbapi.connect"
    )
    assert adbc_core.resolve_dialect_from_driver_path("adbc_driver_quack.dbapi.connect") == "duckdb"
    assert adbc_core.resolve_dialect_from_config({"uri": "quack+tls://localhost:8815"}) == "duckdb"
    quack_cfg = adbc_core.build_connection_config({"uri": "quack+tls://localhost:8815", "token": "my-quack-token"})
    assert quack_cfg["db_kwargs"]["adbc.quack.token"] == "my-quack-token"


def test_sqlspec_067_statement_cache_holder_and_duckdb_type_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify shared StatementCacheHolder, zero-copy AST sharing, DuckDB type contract, and PEP 562 lazy barrels."""
    for pkg in (sqlspec_pkg, dialects_pkg, events_pkg, storage_pkg):
        assert hasattr(pkg, "__getattr__")
        assert hasattr(pkg, "__dir__")
    for pkg in (sqlspec_pkg, events_pkg, storage_pkg):
        assert hasattr(pkg, "_EXPORTS")
    assert utils_pkg.__all__ == ()

    sqlite_cfg = SqliteConfig(connection_config={"database": ":memory:"})
    holder = sqlite_cfg.driver_features["_statement_cache_holder"]
    assert isinstance(holder, StatementCacheHolder)
    with sqlite_cfg.provide_session() as s1, sqlite_cfg.provide_session() as s2:
        s1_any: Any = s1
        s2_any: Any = s2
        assert s1_any._cache_holder is holder
        assert s2_any._cache_holder is holder
        assert s1_any._statement_cache is s2_any._statement_cache
        assert s1_any._cache_holder.rebind_processor is s2_any._cache_holder.rebind_processor

    parsed_expr = sqlglot.parse_one("SELECT 1")
    state = ProcessedState(
        compiled_sql="SELECT 1",
        execution_parameters=[],
        parsed_expression=parsed_expr,
        operation_type="SELECT",
        expression_is_shared=True,
    )
    assert state.expression_is_shared is True
    owned_expr = state.ensure_owned_expression()
    assert owned_expr is not None
    assert owned_expr is not parsed_expr
    assert state.expression_is_shared is False

    duckdb_core = _load_adapter_core_module(monkeypatch, "duckdb")
    assert duckdb_core.ARROW_MIN_ROWS == 64
    assert callable(duckdb_core.description_has_arrow_divergent_types)
    assert duckdb_core.description_has_arrow_divergent_types([("id", "INTEGER", None, None, None, None, None)]) is False
    assert (
        duckdb_core.description_has_arrow_divergent_types([("big_id", "HUGEINT", None, None, None, None, None)]) is True
    )


def test_sqlspec_071_query_builder_data_dictionary_and_extensions_contract() -> None:
    """Validate sqlspec 0.70.0-0.71.1 query builder, data dictionary, dialects, and extension helpers."""
    null_eq = sql.select("*").from_("users").where_eq("deleted_at", None).build(dialect="postgres")
    assert "IS NULL" in null_eq.sql.upper()
    assert not null_eq.parameters

    null_neq = sql.select("*").from_("users").where_neq("deleted_at", None).build(dialect="postgres")
    assert "IS NULL" in null_neq.sql.upper()
    assert "NOT" in null_neq.sql.upper()
    assert not null_neq.parameters

    not_any_built = (
        sql.select("*").from_("users").where(sql.not_any_("status", ["suspended", "banned"])).build(dialect="postgres")
    )
    assert "<> ALL" in not_any_built.sql.upper() or "NOT" in not_any_built.sql.upper()
    assert len(not_any_built.parameters) == 2

    subq = sql.select("user_id").from_("blocks").where_eq("reason", "spam")
    exists_built = sql.select("*").from_("users").where(sql.exists_(subq)).build(dialect="postgres")
    assert "spam" in exists_built.parameters.values()

    any_built = sql.select("*").from_("users").where(sql.column("id") == sql.any_(subq)).build(dialect="postgres")
    assert "spam" in any_built.parameters.values()

    with pytest.raises(SQLBuilderError):
        sql.select("*").from_("users").where(sql.in_([1, 2, 3]))

    for vector_flag_dialect in ("bigquery", "spanner"):
        assert get_dialect_config(vector_flag_dialect).get_feature_flag("supports_vectors") is True
    for vector_version_dialect in ("cockroachdb", "duckdb", "oracle"):
        assert get_dialect_config(vector_version_dialect).get_feature_version("supports_vectors") is not None

    sqlite_cfg = SqliteConfig(connection_config={"database": ":memory:"})
    assert resolve_adapter_name(sqlite_cfg) == "sqlite"
    assert (
        resolve_extension_store_class(
            sqlite_cfg,
            extension="litestar",
            store_attr="litestar_store_class",
            store_suffix="Store",
        )
        is not None
    )
    assert hasattr(SqliteConfig, "adapter_name")
    assert hasattr(SqliteConfig, "litestar_store_class")

    assert issubclass(Sybase, sqlglot.Dialect)
    assert issubclass(SQLAnywhere, sqlglot.Dialect)
    assert "Sybase" in dialects_pkg.__all__
    assert "SQLAnywhere" in dialects_pkg.__all__

    assert callable(CreateTable.from_metadata)
    assert callable(CreateTable.from_arrow_schema)
    assert callable(CreateTable.from_records)
    assert callable(CreateIndex.from_metadata)
    assert callable(compile_table_ddl_results)

    cli_group = add_migration_commands(get_sqlspec_group())
    assert "dump-schema" in cli_group.commands


def test_sqlspec_074_contracts(tmp_path: Path) -> None:
    """Verify sqlspec 0.74.3 builder ergonomics, Arrow reader, T-SQL DECLARE, StorageRegistry, adapters, and schemas."""
    pair_ordered = sql.select("u.id", "u.name").from_("users", alias="u").order_by("u.name", "desc", "u.id", "asc")
    assert '"u"."name" DESC' in pair_ordered.build(dialect="postgres").sql

    tuple_ordered = (
        sql.select("u.id", "u.name").from_("users", alias="u").order_by(("u.name", "desc", "last"), ("u.id", "asc"))
    )
    assert '"u"."name" DESC NULLS LAST' in tuple_ordered.build(dialect="postgres").sql

    with pytest.raises(SQLBuilderError):
        sql.select("id").from_("users").order_by("desc")

    with pytest.raises(SQLBuilderError):
        sql.select("a = 1").from_("users")

    pa: Any = importlib.import_module("pyarrow")
    batch = pa.record_batch({"id": [1, 2], "name": ["Ada", "Lin"]})
    reader = pa.RecordBatchReader.from_batches(batch.schema, [batch])
    arrow_result = ArrowResult(statement=SQL("SELECT 1"), data=reader)
    raw_reader = arrow_result.get_data()
    assert raw_reader.read_all().num_rows == 2
    with pytest.raises(ValueError, match="already handed out"):
        len(arrow_result)

    pv = ParameterValidator()
    tsql_params = pv.extract_parameters(
        (
            "DECLARE @cutoff DATETIME2 = GETUTCDATE(); "
            "SELECT * FROM logs WHERE created_at >= @cutoff AND tenant_id = @tenant_id"
        ),
        dialect="tsql",
    )
    assert [param.name for param in tsql_params] == ["tenant_id"]

    for method_name in ("unregister_backend", "is_backend_registered", "list_backends", "clear_backends"):
        assert callable(getattr(StorageRegistry, method_name))

    assert issubclass(SnowflakeConfig, object)
    assert issubclass(TeradataConfig, object)
    assert "enable_stage_parquet_load" in SnowflakeDriverFeatures.__annotations__
    assert "query_band" in TeradataDriverFeatures.__annotations__
    assert issubclass(SnowflakeADKStore, object)
    assert issubclass(SnowflakeADKMemoryStore, object)
    assert issubclass(TeradataADKStore, object)
    assert issubclass(TeradataADKMemoryStore, object)

    with pytest.raises(ImproperConfigurationError, match="PsycopgSyncConfig"):
        PsycopgAsyncConfig(driver_features={"enable_alloydb": True})

    export_sync_params = inspect.signature(export_table_fixtures_sync).parameters
    assert {"max_shard_bytes", "max_rows_per_shard"}.issubset(export_sync_params)

    resolved_tmp = tmp_path.resolve()
    registry_any: Any = storage_registry
    instances: dict[Any, Any] = registry_any._instances
    instances[resolved_tmp.as_uri()] = storage_registry.get(resolved_tmp, backend="local")

    async def _run_export() -> dict[str, int]:
        cfg = AiosqliteConfig(connection_config={"database": ":memory:"})
        try:
            async with cfg.provide_session() as session:
                await session.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT)")
                await session.execute("INSERT INTO items (id, label) VALUES (1, 'a'), (2, 'b')")
                return await export_table_fixtures_async(
                    session,
                    resolved_tmp,
                    tables=["items"],
                    compress=False,
                    jsonl=True,
                    max_shard_bytes=1024,
                    max_rows_per_shard=1,
                )
        finally:
            await cfg.close_pool()

    exported_counts = asyncio.run(_run_export())
    assert exported_counts == {"items": 2}

    assert inspect.signature(SyncDriverAdapterBase.to_schema).parameters["normalize_nested"].default is True
    assert inspect.signature(to_schema).parameters["normalize_nested"].default is False

    class NestedChild(msgspec.Struct, rename="camel"):
        first_name: str

    class NestedParent(msgspec.Struct):
        child: NestedChild

    converted = to_schema({"child": {"first_name": "Ada"}}, schema_type=NestedParent, normalize_nested=True)
    assert converted.child.first_name == "Ada"
    with pytest.raises(msgspec.ValidationError):
        to_schema({"child": {"first_name": "Ada"}}, schema_type=NestedParent)


def test_sqlspec_075_contracts() -> None:
    """Verify sqlspec 0.74.4-0.75.2 Arrow reader reuse, ORDER BY parsing, Databricks, and Snowflake contracts."""
    pa: Any = importlib.import_module("pyarrow")
    batch = pa.record_batch({"id": [1, 2], "name": ["Ada", "Lin"]})
    reader = pa.RecordBatchReader.from_batches(batch.schema, [batch])
    arrow_result = ArrowResult(statement=SQL("SELECT 1"), data=reader)
    assert len(arrow_result) == 2
    fresh_reader = arrow_result.get_data()
    assert fresh_reader.read_all().num_rows == 2

    with pytest.raises(SQLBuilderError):
        sql.select("id").from_("users").order_by(cast("Any", ["name"]))

    with pytest.raises(SQLParsingError):
        SQL("SELECT id FROM users").order_by(cast("Any", 123))

    inline_asc = SQL("SELECT id FROM users", statement_config=StatementConfig(enable_parsing=False)).order_by("id ASC")
    assert "ASC" in inline_asc.sql.upper()

    sysdate_select = sql.select("sysdate", dialect="oracle").build(dialect="oracle").sql
    assert "SYSDATE" in sysdate_select.upper()
    assert '"SYSDATE"' not in sysdate_select.upper()

    sysdate_order = sql.select("id", dialect="oracle").from_("t").order_by("sysdate desc").build(dialect="oracle").sql
    assert "SYSDATE DESC" in sysdate_order.upper()

    assert DatabricksConfig.adapter_name == "databricks"
    assert DatabricksConfig.supports_transactions is False
    assert DatabricksConfig.supports_native_arrow_export is True
    assert DatabricksConfig.supports_native_arrow_import is True
    assert DatabricksConfig.supports_arrow_streaming is True
    assert issubclass(DatabricksADKStore, BaseSyncADKStore)
    assert issubclass(DatabricksADKMemoryStore, BaseSyncADKMemoryStore)
    assert issubclass(DatabricksEventQueueStore, BaseEventQueueStore)
    assert issubclass(DatabricksStore, BaseSQLSpecStore)
    assert issubclass(DatabricksSyncMigrationTracker, SyncMigrationTracker)
    assert callable(DatabricksSyncMigrationTracker.catalog_schema_name)

    assert callable(snowflake_escape_literal_percent)
    assert importlib.util.find_spec("sqlspec.adapters.pg8000") is not None
    assert importlib.util.find_spec("sqlspec.adapters.pydrda") is not None
    assert importlib.util.find_spec("sqlspec.adapters.databricks") is not None


def test_sqlspec_076_contracts(tmp_path: Path) -> None:
    """Verify sqlspec 0.76.0-0.76.2 checksums, verify/fix CLI, multi-key fixtures, events, cache, and hydration."""
    for symbol in (
        AuditDirection,
        ChecksumFormat,
        ChecksumMatch,
        DriftSection,
        MigrationChecksums,
    ):
        assert symbol is not None
    assert callable(canonicalize_sql_sections)
    assert callable(canonicalize_python_sections)
    assert callable(match_migration_checksums)
    assert callable(read_git_ref_migration_files)

    cli_group = add_migration_commands(get_sqlspec_group())
    assert "verify" in cli_group.commands
    verify_opts = {opt for param in cli_group.commands["verify"].params for opt in param.opts}
    assert {"--strict", "--fail-on-pending", "--against-ref", "--json"}.issubset(verify_opts)
    upgrade_opts = {opt for param in cli_group.commands["upgrade"].params for opt in param.opts}
    downgrade_opts = {opt for param in cli_group.commands["downgrade"].params for opt in param.opts}
    fix_opts = {opt for param in cli_group.commands["fix"].params for opt in param.opts}
    assert "--no-verify-checksums" in upgrade_opts
    assert "--no-verify-checksums" in downgrade_opts
    assert {"--accept-checksums", "--versions"}.issubset(fix_opts)

    assert "down_checksum" in inspect.signature(SyncMigrationTracker.record_migration).parameters
    assert "down_checksum" in inspect.signature(SyncMigrationTracker.update_checksum).parameters
    assert hasattr(AsyncEventChannel, "subscribe")
    assert not hasattr(SyncEventChannel, "subscribe")

    assert isinstance(sqlspec_cache.__dict__["_statement_cache_holders"], WeakKeyDictionary)
    assert callable(clear_all_caches)

    class HydrateStruct(msgspec.Struct):
        id: int
        name: str

    assert callable(try_hydrate_tuple_row)
    assert callable(try_hydrate_tuple_rows)
    assert callable(try_hydrate_tuple_row_to_msgspec)
    assert callable(try_hydrate_tuple_rows_to_msgspec)
    hydrated_one = try_hydrate_tuple_row_to_msgspec((1, "Ada"), ["id", "name"], HydrateStruct)
    hydrated_many = try_hydrate_tuple_rows_to_msgspec([(1, "Ada"), (2, "Lin")], ["id", "name"], HydrateStruct)
    assert hydrated_one == HydrateStruct(id=1, name="Ada")
    assert hydrated_many == [HydrateStruct(id=1, name="Ada"), HydrateStruct(id=2, name="Lin")]

    sqlspec_root = Path(inspect.getfile(sqlspec_pkg)).resolve().parent
    duckdb_cfg_src = (sqlspec_root / "adapters" / "duckdb" / "config.py").read_text(encoding="utf-8")
    sybase_cfg_src = (sqlspec_root / "adapters" / "sybase" / "config.py").read_text(encoding="utf-8")
    adbc_driver_src = (sqlspec_root / "adapters" / "adbc" / "driver.py").read_text(encoding="utf-8")
    assert "max_idle_task_connections" in duckdb_cfg_src
    assert "enable_arrow_ingest" in duckdb_cfg_src
    assert "enable_lowercase_column_names" in sybase_cfg_src
    assert "_DUCKDB_ADBC_INGEST_BATCH_SIZE" in adbc_driver_src

    dd_sql_dir = (
        Path(inspect.getfile(SqliteDriver)).resolve().parents[2] / "data_dictionary" / "dialects" / "sqlite" / "sql"
    )
    resolved_tmp = tmp_path.resolve()
    registry_any: Any = storage_registry
    instances: dict[Any, Any] = registry_any._instances
    for directory in (resolved_tmp, dd_sql_dir):
        instances[directory.as_uri()] = storage_registry.get(directory, backend="local")

    config = SQLSpec().add_config(SqliteConfig(connection_config={"database": ":memory:"}))
    with config.provide_session() as session:
        session.execute(
            "CREATE TABLE rules (id INTEGER PRIMARY KEY, scope_id TEXT NOT NULL, rule_key TEXT NOT NULL, "
            "label TEXT NOT NULL, UNIQUE (scope_id, rule_key))"
        )
        session.execute("INSERT INTO rules (id, scope_id, rule_key, label) VALUES (1, 'global', 'r1', 'v1')")
        fixture_file = resolved_tmp / "rules.jsonl"
        fixture_file.write_text(
            '{"id": 1, "scope_id": "global", "rule_key": "r1", "label": "v2"}\n'
            '{"id": 2, "scope_id": "global", "rule_key": "r2", "label": "new"}\n',
            encoding="utf-8",
        )
        counts = load_table_fixtures_sync(
            session,
            resolved_tmp,
            tables=["rules"],
            conflict_keys={"rules": (("id",), ("scope_id", "rule_key"))},
        )
        assert counts == {"rules": 2}
        rows = session.select("SELECT id, rule_key, label FROM rules ORDER BY id")
        assert rows == [
            {"id": 1, "rule_key": "r1", "label": "v2"},
            {"id": 2, "rule_key": "r2", "label": "new"},
        ]


@pytest.mark.parametrize("cmd_cls", [SyncMigrationCommands, AsyncMigrationCommands])
def test_sqlspec_0762_migration_command_signatures(cmd_cls: type[Any]) -> None:
    """Verify sync and async migration command classes expose 0.76.x checksum and verify parameters."""
    assert "verify_checksums" in inspect.signature(cmd_cls.upgrade).parameters
    assert "verify_checksums" in inspect.signature(cmd_cls.downgrade).parameters
    assert "against_ref" in inspect.signature(cmd_cls.verify).parameters
    assert {"accept_checksums", "versions"}.issubset(inspect.signature(cmd_cls.fix).parameters)


@pytest.mark.parametrize(
    ("adapter_name", "expected_export", "expected_import"),
    [
        ("pg8000", True, False),
        ("pydrda", True, False),
        ("databricks", True, True),
        ("pymssql", True, True),
        ("db2", True, False),
    ],
)
def test_sqlspec_075_adapter_arrow_capability_flags(
    adapter_name: str,
    expected_export: bool,
    expected_import: bool,
) -> None:
    """Verify adapter config Arrow export/import capability flags without importing optional drivers."""
    config_path = Path(inspect.getfile(sqlspec_pkg)).resolve().parent / "adapters" / adapter_name / "config.py"
    tree = ast.parse(config_path.read_text(encoding="utf-8"))
    found_export: list[bool] = []
    found_import: list[bool] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name.endswith("Config"):
            for item in node.body:
                if not isinstance(item, ast.AnnAssign) or not isinstance(item.target, ast.Name):
                    continue
                if not isinstance(item.value, ast.Constant):
                    continue
                if item.target.id == "supports_native_arrow_export":
                    found_export.append(bool(item.value.value))
                elif item.target.id == "supports_native_arrow_import":
                    found_import.append(bool(item.value.value))
    assert found_export and all(flag is expected_export for flag in found_export)
    assert found_import and all(flag is expected_import for flag in found_import)


def _load_adapter_core_module(monkeypatch: pytest.MonkeyPatch, adapter_name: str) -> Any:
    """Load an adapter's pure-Python core module directly from site-packages without importing its driver __init__."""
    adapter_dir = Path(inspect.getfile(sqlspec_pkg)).resolve().parent / "adapters" / adapter_name
    pkg_name = f"sqlspec.adapters.{adapter_name}"
    if pkg_name not in sys.modules:
        pkg_mod = ModuleType(pkg_name)
        pkg_mod.__path__ = [str(adapter_dir)]
        monkeypatch.setitem(sys.modules, pkg_name, pkg_mod)
    core_path = adapter_dir / "core.py"
    spec = importlib.util.spec_from_file_location(f"{pkg_name}.core", core_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, f"{pkg_name}.core", module)
    spec.loader.exec_module(module)
    return module


def _load_spanner_packages(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Import Spanner adapter packages with fallback stubs when google-cloud-spanner is absent from the test venv."""
    typing_path = Path(inspect.getfile(sqlspec_pkg)).resolve().parent / "adapters" / "spanner" / "_typing.py"
    spec = importlib.util.spec_from_file_location("sqlspec.adapters.spanner._typing", typing_path)
    assert spec is not None
    assert spec.loader is not None
    typing_mod: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(typing_mod)

    for export_name, (mod_name, attr_name) in typing_mod._LAZY_DRIVER_EXPORTS.items():
        try:
            resolved = getattr(importlib.import_module(mod_name), attr_name, None)
        except ModuleNotFoundError:
            resolved = None
        if resolved is None:
            resolved = type(
                attr_name,
                (),
                {
                    "STRING": "STRING",
                    "TIMESTAMP": "TIMESTAMP",
                    "BYTES": "BYTES",
                    "INT64": "INT64",
                    "JSON": "JSON",
                    "FLOAT64": "FLOAT64",
                    "BOOL": "BOOL",
                    "READ_WRITE": "READ_WRITE",
                },
            )
        setattr(typing_mod, export_name, resolved)

    monkeypatch.setitem(sys.modules, "sqlspec.adapters.spanner._typing", typing_mod)
    return {
        "spanner": importlib.import_module("sqlspec.adapters.spanner"),
        "data_dictionary": importlib.import_module("sqlspec.adapters.spanner.data_dictionary"),
        "adk": importlib.import_module("sqlspec.adapters.spanner.adk"),
        "artifact_store": importlib.import_module("sqlspec.adapters.spanner.adk.artifact_store"),
        "litestar": importlib.import_module("sqlspec.adapters.spanner.litestar"),
        "events": importlib.import_module("sqlspec.adapters.spanner.events"),
    }
