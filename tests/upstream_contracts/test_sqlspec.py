"""Upstream contract tests for public APIs and behaviors documented in skills/sqlspec."""

import ast
import asyncio
import importlib
import importlib.util
import inspect
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import msgspec
import pytest
import sqlglot
import sqlspec as sqlspec_pkg
import sqlspec.dialects as dialects_pkg
import sqlspec.driver as driver_pkg
import sqlspec.extensions.events as events_pkg
import sqlspec.storage as storage_pkg
import sqlspec.utils as utils_pkg
from google.adk.sessions.base_session_service import GetSessionConfig
from sqlspec import (
    SQL,
    LoggingConfig,
    ObservabilityConfig,
    RedactionConfig,
    SQLFileLoader,
    SQLSpec,
    StackResult,
    StatementStack,
    TelemetryConfig,
    nanoid,
    sql,
    uuid4,
    uuid6,
    uuid7,
)
from sqlspec.adapters.aiosqlite import AiosqliteConfig, AiosqliteDriver, AiosqliteDriverFeatures
from sqlspec.adapters.cockroach_psycopg import CockroachPsycopgDriverFeatures
from sqlspec.adapters.databricks import DatabricksConfig
from sqlspec.adapters.duckdb import adk as duckdb_adk
from sqlspec.adapters.duckdb import litestar as duckdb_litestar
from sqlspec.adapters.psycopg import PsycopgAsyncConfig, PsycopgDriverFeatures
from sqlspec.adapters.snowflake import SnowflakeConfig, SnowflakeDriverFeatures
from sqlspec.adapters.snowflake.core import escape_literal_percent as snowflake_escape_literal_percent
from sqlspec.adapters.sqlite import SqliteConfig, SqliteDriver, SqliteDriverFeatures
from sqlspec.adapters.sqlite import litestar as sqlite_litestar
from sqlspec.adapters.teradata import TeradataConfig, TeradataDriverFeatures
from sqlspec.builder import CreateIndex, CreateTable, Merge, compile_table_ddl_results
from sqlspec.cli import add_migration_commands, get_sqlspec_group
from sqlspec.config import EventsConfig
from sqlspec.core import ParameterStyle, ParameterStyleConfig, StatementConfig
from sqlspec.core.cache import clear_all_caches, get_cache_statistics
from sqlspec.core.config_runtime import (
    build_postgres_extension_probe_names,
    is_postgres_extension_active,
    resolve_postgres_extension_state,
)
from sqlspec.core.filters import (
    CursorFilter,
    CursorKey,
    OrderByFilter,
    normalize_cursor_keys,
)
from sqlspec.core.parameters import ParameterValidator
from sqlspec.core.parameters._declared import is_registered_json_wrapper, register_param_wrapper
from sqlspec.core.result import ArrowResult, SQLResult
from sqlspec.core.statement import ProcessedState
from sqlspec.core.type_converter import hash_callable
from sqlspec.data_dictionary import get_dialect_config
from sqlspec.dialects import DB2
from sqlspec.dialects.db2 import DB2Tokenizer
from sqlspec.dialects.postgres import ParadeDB, PGTextSearch, PGVector
from sqlspec.dialects.spanner import (
    Spangres,
    Spanner,
    SpannerGraphTable,
    SpannerPropertyGraph,
    graph_table,
)
from sqlspec.dialects.sybase import SQLAnywhere, Sybase
from sqlspec.driver import SyncDriverAdapterBase
from sqlspec.exceptions import (
    ImproperConfigurationError,
    OperationalError,
    SQLBuilderError,
    SQLParsingError,
)
from sqlspec.extensions.events import (
    AsyncEventChannel,
    EventRuntimeHints,
    SyncEventChannel,
    claim_verified,
    lock_clause,
    row_limit_clause,
    select_limit_prefix,
)
from sqlspec.extensions.litestar import SQLSpecPlugin
from sqlspec.extensions.litestar import handlers as litestar_handlers
from sqlspec.extensions.litestar.channels import SQLSpecChannelsBackend
from sqlspec.extensions.litestar.providers import ChoiceField, FieldNameType, FilterConfig, create_filter_dependencies
from sqlspec.loader import SlotDeclaration
from sqlspec.migrations.checksum import (
    canonicalize_python_sections,
    canonicalize_sql_sections,
    match_migration_checksums,
)
from sqlspec.migrations.commands import AsyncMigrationCommands, SyncMigrationCommands
from sqlspec.migrations.tracker import AsyncMigrationTracker, SyncMigrationTracker
from sqlspec.migrations.utils import read_git_ref_migration_files
from sqlspec.service import SQLSpecSyncService
from sqlspec.storage import StorageRegistry, resolve_storage_path, storage_registry
from sqlspec.storage.backends.local import LocalStore
from sqlspec.storage.errors import is_missing_error
from sqlspec.utils import concurrency as concurrency_mod
from sqlspec.utils.adapters import resolve_adapter_name, resolve_extension_store_class
from sqlspec.utils.config_tools import normalize_connection_config, parse_mysql_dsn, parse_odbc_connection_string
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
    try_hydrate_tuple_rows,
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


def _load_adapter_core_module(monkeypatch: pytest.MonkeyPatch, adapter_name: str) -> Any:
    """Load an adapter pure-Python core module without importing its optional driver package."""
    adapter_dir = Path(inspect.getfile(sqlspec_pkg)).resolve().parent / "adapters" / adapter_name
    pkg_name = f"sqlspec.adapters.{adapter_name}"
    if pkg_name not in sys.modules:
        pkg_mod = ModuleType(pkg_name)
        pkg_mod.__path__ = [str(adapter_dir)]
        monkeypatch.setitem(sys.modules, pkg_name, pkg_mod)
    core_path = adapter_dir / "core.py"
    spec = importlib.util.spec_from_file_location(f"{pkg_name}.core", core_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, f"{pkg_name}.core", module)
    spec.loader.exec_module(module)
    return module


def test_core_exports_and_078_relocations() -> None:
    """Verify core exports, 0.77/0.78 relocations, plugin bases, and retired symbols."""
    assert "sqlspec" in inspect.signature(SQLSpecPlugin).parameters
    assert any(base.__name__ == "InitPlugin" for base in SQLSpecPlugin.__mro__)
    assert {
        "db_replica_connection_provider_maker",
        "db_replica_pool_provider_maker",
        "db_replica_session_provider_maker",
        "db_routing_session_provider_maker",
    } <= set(litestar_handlers.__all__)

    assert not hasattr(sqlspec_pkg.core, "CorrelationExtractor")
    assert {"CorrelationExtractor", "CorrelationScope"} <= set(
        importlib.import_module("sqlspec.utils.correlation").__all__
    )
    assert callable(hash_callable)
    assert callable(cast("Any", driver_pkg).encode_arrow_batch_pg_binary)
    assert callable(cast("Any", driver_pkg).iter_pgcopy_binary_chunks_async)

    assert callable(register_param_wrapper)
    assert callable(is_registered_json_wrapper)
    assert "declared_json_coercer" in inspect.signature(ParameterStyleConfig).parameters
    assert "enable_free_threaded_pool_tuning" in PsycopgDriverFeatures.__annotations__
    assert "enable_free_threaded_pool_tuning" in CockroachPsycopgDriverFeatures.__annotations__
    assert {
        "create_event_loop",
        "create_runner",
        "run_async",
        "shield_cleanup",
        "checkpoint",
        "current_task_id",
        "PortalProvider",
        "PortalManager",
        "CapacityLimiter",
        "SyncLoopShardedResource",
        "AsyncLoopShardedResource",
    } <= set(dir(concurrency_mod))
    assert all(
        callable(fn)
        for fn in (
            sql.select,
            sql.insert,
            sql.update,
            sql.delete,
            sql.merge,
            sql.upsert,
            sql.create_table,
            sql.alter_table,
            sql.drop_table,
            uuid4,
            uuid6,
            uuid7,
            nanoid,
            normalize_cursor_keys,
            resolve_storage_path,
        )
    )
    assert {
        "ReplicaGroup",
        "ReplicaSpec",
        "TenantContext",
        "ObservabilityConfig",
        "LoggingConfig",
        "TelemetryConfig",
        "RedactionConfig",
    } <= set(sqlspec_pkg.__all__)
    assert {
        "SQLSpecAsyncService",
        "SQLSpecSyncService",
    } <= set(importlib.import_module("sqlspec.service").__all__)
    assert {"OffsetPagination", "CursorPagination", "Pagination"} <= set(
        importlib.import_module("sqlspec.core").__all__
    )
    assert {
        "LimitOffsetFilter",
        "CursorFilter",
        "CursorKey",
        "OrderByFilter",
        "SearchFilter",
        "NotInSearchFilter",
        "OnBeforeAfterFilter",
        "AnyCollectionFilter",
        "NotAnyCollectionFilter",
        "BooleanFilter",
        "ChoicesFilter",
    } <= set(importlib.import_module("sqlspec.core.filters").__all__)


def test_retired_symbols_and_cli_surface() -> None:
    """Verify retired symbols from packs/sqlspec.toml remain absent and CLI commands match."""
    commands = add_migration_commands(get_sqlspec_group()).commands
    assert {
        "init",
        "create-migration",
        "upgrade",
        "downgrade",
        "verify",
        "show-current-revision",
        "stamp",
        "fix",
        "squash",
        "dump-schema",
        "show-config",
        "adk",
    } <= set(commands)
    assert "database" not in commands
    assert {"--strict", "--fail-on-pending", "--against-ref", "--json"} <= {
        opt for param in commands["verify"].params for opt in param.opts
    }
    assert "--no-verify-checksums" in {opt for param in commands["upgrade"].params for opt in param.opts}
    assert "--no-verify-checksums" in {opt for param in commands["downgrade"].params for opt in param.opts}
    assert {"--accept-checksums", "--versions"} <= {opt for param in commands["fix"].params for opt in param.opts}

    assert not hasattr(sqlspec_pkg, "pgbouncer_mode")
    assert not hasattr(sqlspec_pkg, "run_postgres_service")
    assert not hasattr(sqlite_litestar, "SQLiteStore")
    assert not hasattr(duckdb_litestar, "DuckdbStore")
    assert not hasattr(duckdb_adk, "DuckdbADKStore")
    assert not hasattr(duckdb_adk, "DuckdbADKMemoryStore")

    adbc_litestar_dir = Path(inspect.getfile(sqlspec_pkg)).resolve().parent / "adapters" / "adbc" / "litestar"
    for filename in ("__init__.py", "store.py"):
        tree = ast.parse((adbc_litestar_dir / filename).read_text(encoding="utf-8"))
        defined = {
            node.name for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        }
        assert "ADBCStore" not in defined

    obs = ObservabilityConfig(
        logging=LoggingConfig(include_sql_hash=True),
        telemetry=TelemetryConfig(enable_spans=False),
        redaction=RedactionConfig(mask_parameters=True),
    )
    assert obs.logging is not None
    assert obs.logging.include_sql_hash is True


def test_storage_local_delete_and_exports(tmp_path: Path) -> None:
    """Verify StorageRegistry exports, LocalStore missing_ok deletes, and backend management methods."""
    assert isinstance(storage_registry, StorageRegistry)
    assert callable(is_missing_error)
    assert {
        "AsyncStoragePipeline",
        "SyncStoragePipeline",
        "StorageCapabilities",
        "ResolvedStorageTarget",
        "StorageBridgeJob",
        "StorageTelemetry",
        "StorageDestination",
        "StorageFormat",
    } <= set(storage_pkg.__all__)
    assert {
        "unregister_backend",
        "is_backend_registered",
        "list_backends",
        "clear_backends",
    } <= {name for name, _ in inspect.getmembers(StorageRegistry, predicate=callable)}

    local_store = LocalStore(str(tmp_path))
    local_store.delete_sync("does-not-exist.txt", missing_ok=True)
    local_store.delete_many_sync(["missing-a.txt", "missing-b.txt"])
    asyncio.run(local_store.delete_async("does-not-exist.txt", missing_ok=True))
    asyncio.run(local_store.delete_many_async(["missing-a.txt", "missing-b.txt"]))


def test_loader_fragments_includes_and_slots(tmp_path: Path) -> None:
    """Verify SQLFileLoader fragments, includes, and dynamic slot defaults and overrides."""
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
    sql_file = tmp_path.resolve() / "queries.sql"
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

    overridden = loader.get_sql(
        "list_users",
        extra_where=SQL("role = :role", {"role": "admin"}),
        order_clause="email ASC",
    )
    assert "email ASC" in overridden.sql


def test_config_backed_service_and_cursor_pagination() -> None:
    """Verify config-backed SQLSpecSyncService, nested savepoints, and cursor pagination."""

    class UserService(SQLSpecSyncService[SqliteDriver]):
        __slots__ = ("custom_tag",)

        def __init__(self, config: SqliteConfig, loader: SQLFileLoader) -> None:
            super().__init__(config=config, loader=loader)
            self.custom_tag = "users"

    config = SQLSpec().add_config(SqliteConfig(connection_config={"database": ":memory:"}))
    service = UserService(config=config, loader=SQLFileLoader())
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
    assert len(page1.items) == 2
    assert page1.has_next is True
    assert page1.has_previous is False
    assert page1.next_cursor is not None

    page2 = service.paginate(
        "SELECT id, name FROM users",
        CursorFilter(keys=(CursorKey("id"),), limit=2, cursor=page1.next_cursor),
        schema_type=UserRow,
    )
    assert len(page2.items) == 2
    assert page2.has_next is False


def test_filter_dependencies_contract() -> None:
    """Verify Litestar create_filter_dependencies supports offset and cursor pagination."""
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
    assert {"limit_offset_filter", "filters", "is_active_boolean_filter", "tier_choices_filter"} <= set(offset_deps)

    cursor_config = cast(
        "FilterConfig",
        {
            "pagination_type": "cursor",
            "pagination_size": 25,
            "pagination_cursor_keys": (CursorKey("created_at", sort_order="desc"), "id"),
            "pagination_cursor_secret": "test-cursor-secret",
            "search": "name,email",
        },
    )
    cursor_deps = create_filter_dependencies(cursor_config)
    assert {"cursor_filter", "filters"} <= set(cursor_deps)


def test_query_builder_dml_ddl_and_filters() -> None:
    """Verify CTE DML, upsert, DDL, null equality, quantifiers, and OrderByFilter SQL."""
    cte_update = (
        sql.update("accounts")
        .with_cte("stale_ids", sql.select("id").from_("accounts").where_eq("active", False))
        .set(status="archived")
        .from_("stale_ids")
        .where("accounts.id = stale_ids.id")
    )
    rendered_update = cte_update.build(dialect="postgres").sql
    assert "WITH" in rendered_update and "FROM" in rendered_update

    mysql_insert = (
        sql.insert("metrics", dialect="mysql")
        .columns("metric_key", "total")
        .values("requests", 1)
        .on_duplicate_key_update(total=2)
    )
    assert "ON DUPLICATE KEY UPDATE" in mysql_insert.build(dialect="mysql").sql
    assert isinstance(sql.upsert("metrics", dialect="mysql"), type(mysql_insert))

    ddl = (
        sql.create_table('"app_schema"."AuditEvents"', dialect="postgres")
        .if_not_exists()
        .column('"EventId"', "UUID", primary_key=True)
    )
    rendered_ddl = ddl.build(dialect="postgres").sql
    assert "CREATE TABLE IF NOT EXISTS" in rendered_ddl
    assert '"app_schema"."AuditEvents"' in rendered_ddl

    null_eq = sql.select("*").from_("users").where_eq("deleted_at", None).build(dialect="postgres")
    assert "IS NULL" in null_eq.sql.upper() and not null_eq.parameters
    null_neq = sql.select("*").from_("users").where_neq("deleted_at", None).build(dialect="postgres")
    assert "NOT" in null_neq.sql.upper() and not null_neq.parameters

    not_any_built = (
        sql.select("*").from_("users").where(sql.not_any_("status", ["suspended", "banned"])).build(dialect="postgres")
    )
    assert len(not_any_built.parameters) == 2

    subq = sql.select("user_id").from_("blocks").where_eq("reason", "spam")
    assert (
        "spam" in sql.select("*").from_("users").where(sql.exists_(subq)).build(dialect="postgres").parameters.values()
    )
    assert (
        "spam"
        in sql.select("*")
        .from_("users")
        .where(sql.column("id") == sql.any_(subq))
        .build(dialect="postgres")
        .parameters.values()
    )
    with pytest.raises(SQLBuilderError, match="Unsupported subquery type: list"):
        sql.select("*").from_("users").where(sql.in_([1, 2, 3]))

    order_filter = OrderByFilter(field_name="last_login_at", sort_order="desc", nulls="last")
    filtered = order_filter.append_to_statement(sql.select("id", dialect="postgres").from_("users").to_statement())
    assert "NULLS LAST" in filtered.compile()[0]


def test_query_builder_order_by_vectors_and_dialects() -> None:
    """Verify ORDER BY guardrails, Oracle SYSDATE, vectors, DDL factories, and dialect exports."""
    pair_ordered = sql.select("u.id", "u.name").from_("users", alias="u").order_by("u.name", "desc", "u.id", "asc")
    assert '"u"."name" DESC' in pair_ordered.build(dialect="postgres").sql
    tuple_ordered = sql.select("u.id").from_("users", alias="u").order_by(("u.name", "desc", "last"), ("u.id", "asc"))
    assert '"u"."name" DESC NULLS LAST' in tuple_ordered.build(dialect="postgres").sql

    with pytest.raises(SQLBuilderError, match="sort direction"):
        sql.select("id").from_("users").order_by("desc")
    with pytest.raises(SQLBuilderError, match="expression"):
        sql.select("a = 1").from_("users")
    with pytest.raises(SQLBuilderError, match="Invalid ORDER BY expression"):
        sql.select("id").from_("users").order_by(cast("Any", ["name"]))
    with pytest.raises(SQLParsingError, match="Invalid ORDER BY expression"):
        SQL("SELECT id FROM users").order_by(cast("Any", 123))

    inline_asc = SQL("SELECT id FROM users", statement_config=StatementConfig(enable_parsing=False)).order_by("id ASC")
    assert "ASC" in inline_asc.sql.upper()

    sysdate_sql = sql.select("sysdate", dialect="oracle").build(dialect="oracle").sql
    assert "SYSDATE" in sysdate_sql.upper() and '"SYSDATE"' not in sysdate_sql.upper()
    sysdate_order = sql.select("id", dialect="oracle").from_("t").order_by("sysdate desc").build(dialect="oracle").sql
    assert "SYSDATE DESC" in sysdate_order.upper()

    distance = sql.column("embedding").vector_distance([0.1, 0.2, 0.3], metric="cosine")
    assert (
        "<=>"
        in sql.select("id")
        .from_("documents")
        .where(distance < 0.3)
        .order_by(distance.asc())
        .build(dialect="postgres")
        .sql
    )
    assert all(
        callable(factory)
        for factory in (
            CreateTable.from_metadata,
            CreateTable.from_arrow_schema,
            CreateTable.from_records,
            CreateIndex.from_metadata,
            compile_table_ddl_results,
        )
    )
    assert issubclass(Sybase, sqlglot.Dialect)
    assert issubclass(SQLAnywhere, sqlglot.Dialect)
    assert issubclass(DB2, object)
    assert issubclass(DB2Tokenizer, object)
    assert {"Sybase", "SQLAnywhere"} <= set(dialects_pkg.__all__)


def test_public_cache_sharing_barrels_and_arrow_reader() -> None:
    """Verify public cache sharing and reset, PEP 562 barrels, AST ownership, and ArrowResult."""
    assert all(
        hasattr(pkg, "__getattr__") and hasattr(pkg, "__dir__")
        for pkg in (sqlspec_pkg, dialects_pkg, events_pkg, storage_pkg)
    )
    assert "SQL" in sqlspec_pkg.__all__
    assert "AsyncEventChannel" in events_pkg.__all__
    assert "AsyncStoragePipeline" in storage_pkg.__all__
    assert utils_pkg.__all__ == ()

    clear_all_caches()
    assert get_cache_statistics()["query"].total_operations == 0
    sqlite_cfg = SqliteConfig(connection_config={"database": ":memory:"})
    with sqlite_cfg.provide_session() as s1:
        s1.execute("SELECT 1")
    with sqlite_cfg.provide_session() as s2:
        s2.execute("SELECT 1")
    assert get_cache_statistics()["query"].hits >= 1
    clear_all_caches()
    assert get_cache_statistics()["query"].total_operations == 0

    parsed_expr = sqlglot.parse_one("SELECT 1")
    state = ProcessedState(
        compiled_sql="SELECT 1",
        execution_parameters=[],
        parsed_expression=parsed_expr,
        operation_type="SELECT",
        expression_is_shared=True,
    )
    owned = state.ensure_owned_expression()
    assert owned is not None and owned is not parsed_expr
    assert state.expression_is_shared is False

    pa: Any = importlib.import_module("pyarrow")
    batch = pa.record_batch({"id": [1, 2], "name": ["Ada", "Lin"]})
    stream_first = ArrowResult(statement=SQL("SELECT 1"), data=pa.RecordBatchReader.from_batches(batch.schema, [batch]))
    assert stream_first.get_data().read_all().num_rows == 2
    with pytest.raises(ValueError, match="already handed out"):
        len(stream_first)

    rows_first = ArrowResult(statement=SQL("SELECT 1"), data=pa.RecordBatchReader.from_batches(batch.schema, [batch]))
    assert len(rows_first) == 2
    assert rows_first.get_data().read_all().num_rows == 2


def test_sqlite_driver_surface_and_retired_methods() -> None:
    """Verify retired backup/run_in_transaction methods remain absent and Arrow/storage methods exist."""
    assert not hasattr(SqliteDriver, "backup")
    assert not hasattr(SqliteDriver, "run_in_transaction")
    assert not hasattr(SqliteConfig, "backup")
    assert not hasattr(SqliteConfig, "run_in_transaction")
    assert not hasattr(AiosqliteDriver, "backup")
    assert not hasattr(AiosqliteDriver, "run_in_transaction")
    assert not hasattr(AiosqliteConfig, "backup")
    assert not hasattr(AiosqliteConfig, "run_in_transaction")
    assert callable(SqliteDriver.load_from_arrow)
    assert callable(AiosqliteDriver.load_from_arrow)
    assert callable(SqliteDriver.select_to_storage)
    assert callable(SqliteDriver.transaction)
    assert {"enable_custom_adapters", "custom_window_functions", "default_transaction_mode"} <= set(
        SqliteDriverFeatures.__annotations__
    )
    assert {"enable_custom_adapters", "custom_window_functions", "default_transaction_mode"} <= set(
        AiosqliteDriverFeatures.__annotations__
    )
    assert {"SQLSpecTransactionMiddleware"} <= set(importlib.import_module("sqlspec.extensions.starlette").__all__)
    assert {"FileExistsInStorageError", "AmbiguousIdentifierError"} <= set(
        importlib.import_module("sqlspec.exceptions").__all__
    )


def test_fixtures_schema_hydration_and_stack(tmp_path: Path) -> None:
    """Verify multi-key fixtures, JSON string preservation, schema normalization, hydration, and stack."""
    assert inspect.signature(SyncDriverAdapterBase.to_schema).parameters["normalize_nested"].default is True
    assert inspect.signature(to_schema).parameters["normalize_nested"].default is False
    export_params = inspect.signature(export_table_fixtures_sync).parameters
    assert "file_format" not in export_params
    assert {"max_shard_bytes", "max_rows_per_shard"} <= set(export_params)

    class NestedChild(msgspec.Struct, rename="camel"):
        first_name: str

    class NestedParent(msgspec.Struct):
        child: NestedChild

    assert (
        to_schema({"child": {"first_name": "Ada"}}, schema_type=NestedParent, normalize_nested=True).child.first_name
        == "Ada"
    )
    with pytest.raises(msgspec.ValidationError, match="firstName"):
        to_schema({"child": {"first_name": "Ada"}}, schema_type=NestedParent)

    class HydrateStruct(msgspec.Struct):
        id: int
        name: str

    assert try_hydrate_tuple_row((1, "Ada"), ["id", "name"], HydrateStruct) == HydrateStruct(id=1, name="Ada")
    assert try_hydrate_tuple_rows([(1, "Ada"), (2, "Lin")], ["id", "name"], HydrateStruct) == [
        HydrateStruct(id=1, name="Ada"),
        HydrateStruct(id=2, name="Lin"),
    ]

    resolved_tmp = tmp_path.resolve()
    config = SQLSpec().add_config(SqliteConfig(connection_config={"database": ":memory:"}))
    initial_stack = StatementStack()
    stack = (
        initial_stack.push_execute(
            "CREATE TABLE rules (id INTEGER PRIMARY KEY, scope_id TEXT NOT NULL, "
            "rule_key TEXT NOT NULL, label TEXT NOT NULL, UNIQUE (scope_id, rule_key))"
        )
        .push_execute_many(
            "INSERT INTO rules (id, scope_id, rule_key, label) VALUES (?, ?, ?, ?)",
            [(1, "global", "r1", "v1")],
        )
        .push_execute("SELECT id, rule_key, label FROM rules")
    )
    assert len(initial_stack) == 0
    with config.provide_session() as session:
        results = session.execute_stack(stack)
        assert isinstance(results, tuple) and len(results) == 3
        assert all(isinstance(r, StackResult) for r in results)
        query_result = results[-1].result
        assert isinstance(query_result, SQLResult)
        assert query_result.all() == [{"id": 1, "rule_key": "r1", "label": "v1"}]

        (resolved_tmp / "rules.jsonl").write_text(
            '{"id": 1, "scope_id": "other", "rule_key": "r1", "label": "true", "extra": "ignored"}\n'
            '{"id": 2, "scope_id": "global", "rule_key": "r2", "label": "[1]"}\n',
            encoding="utf-8",
        )
        counts = load_table_fixtures_sync(
            session,
            resolved_tmp,
            tables=["rules"],
            table_order=["nonexistent_table", "rules"],
            conflict_keys={"rules": (("id",), ("scope_id", "rule_key"))},
            ignore_unknown_columns=True,
            exclude_update_columns=["scope_id"],
        )
        assert counts == {"rules": 2}
        assert session.select("SELECT id, scope_id, rule_key, label FROM rules ORDER BY id") == [
            {"id": 1, "scope_id": "global", "rule_key": "r1", "label": "true"},
            {"id": 2, "scope_id": "global", "rule_key": "r2", "label": "[1]"},
        ]
        assert export_table_fixtures_sync(session, resolved_tmp, tables=["rules"], compress=False, jsonl=True) == {
            "rules": 2
        }

    async def _run_async_export() -> dict[str, int]:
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

    assert asyncio.run(_run_async_export()) == {"items": 2}
    assert callable(load_table_fixtures_async)


def test_postgres_extensions_events_migrations_and_utilities() -> None:
    """Verify Postgres extension probing, AlloyDB guard, events, migrations, T-SQL DECLARE, and utilities."""
    assert all(issubclass(cls, object) for cls in (PGVector, ParadeDB, PGTextSearch))
    features: dict[str, Any] = {"enable_pgvector": True, "enable_paradedb": False, "enable_pg_textsearch": True}
    probes = build_postgres_extension_probe_names(
        {"enable_pgvector": True, "enable_paradedb": True, "enable_pg_textsearch": True}
    )
    assert {"vector", "pg_search", "pg_textsearch"} <= set(probes)
    promoted, pgvector_ok, paradedb_ok = resolve_postgres_extension_state(
        StatementConfig(dialect="postgres"), features, detected_extensions={"vector", "pg_textsearch"}
    )
    assert promoted.dialect == "pg_textsearch"
    assert pgvector_ok is True and paradedb_ok is False
    assert is_postgres_extension_active(features, "pg_textsearch") is True

    with pytest.raises(ImproperConfigurationError, match="PsycopgSyncConfig"):
        PsycopgAsyncConfig(driver_features={"enable_alloydb": True})

    tsql_params = ParameterValidator().extract_parameters(
        "DECLARE @cutoff DATETIME2 = GETUTCDATE(); "
        "SELECT * FROM logs WHERE created_at >= @cutoff AND tenant_id = @tenant_id",
        dialect="tsql",
    )
    assert [p.name for p in tsql_params] == ["tenant_id"]

    assert normalize_connection_config({"host": "localhost", "extra": {"port": 5432}}) == {
        "host": "localhost",
        "port": 5432,
    }
    assert all(
        callable(fn)
        for fn in (
            parse_mysql_dsn,
            parse_odbc_connection_string,
            get_env,
            get_env_with_aliases,
            is_env_set,
            claim_verified,
            lock_clause,
            row_limit_clause,
            select_limit_prefix,
            canonicalize_sql_sections,
            canonicalize_python_sections,
            match_migration_checksums,
            read_git_ref_migration_files,
        )
    )
    assert hasattr(AsyncEventChannel, "subscribe") and not hasattr(SyncEventChannel, "subscribe")
    assert issubclass(SQLSpecChannelsBackend, object)
    assert {
        "AuditDirection",
        "ChecksumFormat",
        "ChecksumMatch",
        "DriftSection",
        "MigrationChecksums",
    } <= set(importlib.import_module("sqlspec.migrations.checksum").__all__)

    sync_tracker = SyncMigrationTracker(version_table_name='"app_schema"."DdlMigrations"')
    assert sync_tracker.version_table_schema == "app_schema"
    assert sync_tracker.version_table_name == "DdlMigrations"
    assert sync_tracker.version_table == '"app_schema"."DdlMigrations"'
    assert "down_checksum" in inspect.signature(SyncMigrationTracker.record_migration).parameters
    assert "down_checksum" in inspect.signature(SyncMigrationTracker.update_checksum).parameters
    assert AsyncMigrationTracker(version_table_name="app_schema.ddl_migrations").version_table_schema == "app_schema"

    sqlite_cfg = SqliteConfig(connection_config={"database": ":memory:"})
    assert resolve_adapter_name(sqlite_cfg) == "sqlite"
    assert (
        resolve_extension_store_class(
            sqlite_cfg, extension="litestar", store_attr="litestar_store_class", store_suffix="Store"
        )
        is not None
    )


@pytest.mark.parametrize("dialect_name", ["bigquery", "spanner"])
def test_vector_feature_flag_dialects(dialect_name: str) -> None:
    """Verify dialects advertising native vector support via feature flags."""
    assert get_dialect_config(dialect_name).get_feature_flag("supports_vectors") is True


@pytest.mark.parametrize("dialect_name", ["cockroachdb", "duckdb", "oracle"])
def test_vector_feature_version_dialects(dialect_name: str) -> None:
    """Verify dialects advertising minimum versions for vector support."""
    assert get_dialect_config(dialect_name).get_feature_version("supports_vectors") is not None


@pytest.mark.parametrize("cmd_cls", [SyncMigrationCommands, AsyncMigrationCommands])
def test_migration_command_signatures(cmd_cls: type[Any]) -> None:
    """Verify sync and async migration command classes expose checksum and verify parameters."""
    assert "verify_checksums" in inspect.signature(cmd_cls.upgrade).parameters
    assert "verify_checksums" in inspect.signature(cmd_cls.downgrade).parameters
    assert "against_ref" in inspect.signature(cmd_cls.verify).parameters
    assert {"accept_checksums", "versions"} <= set(inspect.signature(cmd_cls.fix).parameters)


def test_adk_deprecated_but_retained() -> None:
    """Verify ADK exports remain importable in 0.78.0 with bounded-session parameters and emit DeprecationWarning."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        adk_mod: Any = importlib.import_module("sqlspec.extensions.adk")
        prune_report: Any = adk_mod.PruneReport
        session_service: Any = adk_mod.SQLSpecSessionService
        memory_service: Any = adk_mod.SQLSpecMemoryService
        sync_memory_service: Any = adk_mod.SQLSpecSyncMemoryService
        artifact_service: Any = adk_mod.SQLSpecArtifactService
    assert any(issubclass(w.category, DeprecationWarning) for w in caught)
    assert issubclass(session_service, object)
    assert issubclass(memory_service, object)
    assert issubclass(sync_memory_service, object)
    assert issubclass(artifact_service, object)
    assert set(prune_report.__annotations__) == {"deleted_count", "elapsed_ms", "table"}
    assert {"app_name", "user_id", "session_id", "config"} <= set(
        inspect.signature(adk_mod.SQLSpecSessionService.get_session).parameters
    )
    assert {"app_name", "user_id", "order_by", "descending", "limit", "offset"} <= set(
        inspect.signature(adk_mod.SQLSpecSessionService.list_sessions).parameters
    )
    cfg = GetSessionConfig(num_recent_events=200, after_timestamp=1_725_000_000.0)
    assert cfg.num_recent_events == 200


@pytest.mark.parametrize(
    ("helper_name", "valid_kwargs"),
    [
        ("prune_sessions", {"target": object(), "idle_days": 30, "app_name": "app"}),
        ("prune_events", {"target": object(), "older_than_days": 90, "app_name": "app"}),
        ("prune_memory", {"target": object(), "older_than_days": 90, "app_name": "app", "scope": "user"}),
        ("prune_artifacts", {"target": object(), "older_than_days": 90, "app_name": "app"}),
        ("prune_user_state", {"target": object(), "idle_days": 180, "app_name": "app"}),
    ],
)
def test_adk_retention_helpers_reject_unknown_kwargs(helper_name: str, valid_kwargs: dict[str, Any]) -> None:
    """Verify ADK retention helpers accept documented kwargs and reject unknown kwargs with TypeError."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        helper = getattr(importlib.import_module("sqlspec.extensions.adk"), helper_name)
    pending = helper(**valid_kwargs)
    if hasattr(pending, "close"):
        pending.close()
    with pytest.raises(TypeError, match="unsupported_option"):
        helper(target=object(), unsupported_option=1)


def test_cloud_warehouse_and_spanner_dialect_contracts() -> None:
    """Verify Databricks, Snowflake, Teradata, and Spanner dialect graph/vector contracts."""
    assert DatabricksConfig.adapter_name == "databricks"
    assert DatabricksConfig.supports_transactions is False
    assert DatabricksConfig.supports_native_arrow_export is True
    assert DatabricksConfig.supports_native_arrow_import is True
    assert DatabricksConfig.supports_arrow_streaming is True
    assert "enable_stage_parquet_load" in SnowflakeDriverFeatures.__annotations__
    assert callable(snowflake_escape_literal_percent)
    assert issubclass(SnowflakeConfig, object)
    assert issubclass(TeradataConfig, object)
    assert "query_band" in TeradataDriverFeatures.__annotations__
    assert importlib.util.find_spec("sqlspec.adapters.pg8000") is not None
    assert importlib.util.find_spec("sqlspec.adapters.pydrda") is not None

    assert issubclass(Spanner, object) and issubclass(Spangres, object)
    parsed_graph = sqlglot.parse_one(
        "CREATE OR REPLACE PROPERTY GRAPH FinGraph NODE TABLES (Account, Person) "
        "EDGE TABLES (Transfers SOURCE KEY (from_id) REFERENCES Account (id) "
        "DESTINATION KEY (to_id) REFERENCES Account (id))",
        read="spanner",
    )
    assert isinstance(parsed_graph.this, SpannerPropertyGraph)
    assert "DROP PROPERTY GRAPH IF EXISTS FinGraph" in sqlglot.parse_one(
        "DROP PROPERTY GRAPH IF EXISTS FinGraph", read="spanner"
    ).sql("spanner")
    built_gt = graph_table(
        "FinGraph", "(a:Account)-[t:Transfers]->(b:Account)", ["a.id AS id"], where="a.id = @account_id"
    )
    assert isinstance(built_gt, SpannerGraphTable) and "GRAPH_TABLE" in built_gt.sql("spanner")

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


def test_adbc_duckdb_error_mapping_and_duckdb_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify DuckDB ARROW_MIN_ROWS/divergent types and optional ADBC driver mappings."""
    duckdb_core = _load_adapter_core_module(monkeypatch, "duckdb")
    assert duckdb_core.ARROW_MIN_ROWS == 64
    assert duckdb_core.description_has_arrow_divergent_types([("id", "INTEGER", None, None, None, None, None)]) is False
    assert (
        duckdb_core.description_has_arrow_divergent_types([("big_id", "HUGEINT", None, None, None, None, None)]) is True
    )

    if HAS_ADBC:
        adbc_core = _load_adapter_core_module(monkeypatch, "adbc")
        mapped_io = adbc_core.create_mapped_exception(RuntimeError("IO Error: Could not read file"))
        mapped_oom = adbc_core.create_mapped_exception(RuntimeError("Out of Memory Error: failed to pin block"))
        assert isinstance(mapped_io, OperationalError)
        assert isinstance(mapped_oom, OperationalError)
        assert (
            adbc_core.resolve_driver_name("oracle", "oracle://localhost:1521/FREEPDB1")
            == "adbc_driver_oracle.dbapi.connect"
        )
        oracle_cfg = adbc_core.get_statement_config("oracle")
        assert oracle_cfg.parameter_config.default_parameter_style == ParameterStyle.POSITIONAL_COLON
        assert adbc_core.resolve_driver_name("db2", "db2://localhost:50000/testdb") == "adbc_driver_db2.dbapi.connect"
        assert adbc_core.get_statement_config("db2").parameter_config.default_parameter_style == ParameterStyle.QMARK
        assert adbc_core.resolve_driver_name("quack", "quack://localhost:8815") == "adbc_driver_quack.dbapi.connect"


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
def test_adapter_arrow_capability_flags(adapter_name: str, expected_export: bool, expected_import: bool) -> None:
    """Verify adapter Arrow export/import flags via AST without importing optional drivers."""
    config_path = Path(inspect.getfile(sqlspec_pkg)).resolve().parent / "adapters" / adapter_name / "config.py"
    tree = ast.parse(config_path.read_text(encoding="utf-8"))
    found_export: list[bool] = []
    found_import: list[bool] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name.endswith("Config"):
            for item in node.body:
                if (
                    isinstance(item, ast.AnnAssign)
                    and isinstance(item.target, ast.Name)
                    and isinstance(item.value, ast.Constant)
                ):
                    if item.target.id == "supports_native_arrow_export":
                        found_export.append(bool(item.value.value))
                    elif item.target.id == "supports_native_arrow_import":
                        found_import.append(bool(item.value.value))
    assert found_export and all(flag is expected_export for flag in found_export)
    assert found_import and all(flag is expected_import for flag in found_import)


@pytest.mark.skipif(not HAS_DB2, reason="ibm_db not installed")
def test_db2_adapter_contract() -> None:
    """Verify IBM Db2 adapter exports and DB2 dialect SQL rendering."""
    db2 = importlib.import_module("sqlspec.adapters.db2")
    sync_cfg: Any = db2.Db2SyncConfig(connection_config={"database": "testdb", "hostname": "localhost", "port": 50000})
    assert sync_cfg.supports_transactional_ddl is True
    assert sync_cfg.supports_native_arrow_import is False
    rendered = (
        cast("Merge", sql.upsert("products", dialect="db2"))
        .using([{"id": 1, "name": "Widget"}], alias="src")
        .on("products.id = src.id")
        .when_matched_then_update(name="src.name")
        .when_not_matched_then_insert(id="src.id", name="src.name")
        .build(dialect="db2")
        .sql
    )
    assert "MERGE INTO" in rendered and "SYSIBM.SYSDUMMY1" in rendered


@pytest.mark.skipif(not HAS_SPANNER, reason="google-cloud-spanner not installed")
def test_spanner_events_runtime_hints_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Spanner sync/async configs expose EventRuntimeHints and shard_count."""
    typing_path = Path(inspect.getfile(sqlspec_pkg)).resolve().parent / "adapters" / "spanner" / "_typing.py"
    spec = importlib.util.spec_from_file_location("sqlspec.adapters.spanner._typing", typing_path)
    assert spec is not None and spec.loader is not None
    typing_mod: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(typing_mod)
    monkeypatch.setitem(sys.modules, "sqlspec.adapters.spanner._typing", typing_mod)
    spanner_mod = importlib.import_module("sqlspec.adapters.spanner")
    assert "shard_count" in EventsConfig.__annotations__
    for cfg_cls in (spanner_mod.SpannerSyncConfig, spanner_mod.SpannerAsyncConfig):
        cfg = cfg_cls(connection_config={"instance_id": "test", "database_id": "db"})
        hints = cfg.get_event_runtime_hints()
        assert (
            isinstance(hints, EventRuntimeHints)
            and hints.cleanup_on_ack is False
            and hints.use_run_in_transaction is True
        )
