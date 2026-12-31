"""Upstream contract tests for public APIs and behaviors documented in skills/advanced-alchemy."""

import asyncio
import dataclasses
import importlib.util
import inspect
import warnings
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from advanced_alchemy import (
    alembic,
    base,
    cache,
    config,
    exceptions,
    filters,
    mixins,
    operations,
    repository,
    routing,
    service,
    types,
)
from advanced_alchemy.alembic import commands as alembic_commands
from advanced_alchemy.config import common as config_common
from advanced_alchemy.config import routing as routing_config
from advanced_alchemy.extensions import litestar
from advanced_alchemy.extensions.litestar import exception_handler as litestar_exc_handler
from advanced_alchemy.extensions.litestar import filters as litestar_filters
from advanced_alchemy.extensions.litestar import mixins as litestar_mixins
from advanced_alchemy.extensions.litestar import session as litestar_session
from advanced_alchemy.extensions.litestar import store as litestar_store
from advanced_alchemy.extensions.litestar import types as litestar_types
from advanced_alchemy.extensions.litestar.cli import database_group
from advanced_alchemy.mixins import sentinel as sentinel_mixin
from advanced_alchemy.repository import memory as repo_memory
from advanced_alchemy.repository.memory import base as repo_memory_base
from advanced_alchemy.service import _util as service_util
from advanced_alchemy.types import datetime as aa_datetime
from advanced_alchemy.types import encrypted_string
from advanced_alchemy.types import guid as aa_guid
from advanced_alchemy.types import totp as aa_totp
from advanced_alchemy.types.password_hash import base as password_hash_base
from advanced_alchemy.utils import dependencies as dep_utils
from advanced_alchemy.utils import fixtures as aa_fixtures
from advanced_alchemy.utils import serialization as ser_utils
from cryptography.fernet import InvalidToken
from litestar import Litestar
from sqlalchemy import Column, MetaData, String, Table, event
from sqlalchemy.engine import default as sa_default
from sqlalchemy.exc import OperationalError, SAWarning, StatementError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Mapped, Session, mapped_column


def test_core_bases_mixins_and_types_exports() -> None:
    """Verify base, mixin, and type exports referenced by the advanced-alchemy skill."""
    assert {
        "DefaultBase",
        "SQLQuery",
        "UUIDBase",
        "UUIDAuditBase",
        "UUIDv6Base",
        "UUIDv6AuditBase",
        "UUIDv7Base",
        "UUIDv7AuditBase",
        "BigIntBase",
        "BigIntAuditBase",
        "IdentityBase",
        "IdentityAuditBase",
        "NanoIDBase",
        "NanoIDAuditBase",
        "create_registry",
        "metadata_registry",
        "model_to_dict",
        "orm_registry",
    } <= set(base.__all__)
    assert {
        "AuditColumns",
        "AuditColumnsIndexed",
        "SlugKey",
        "UniqueMixin",
        "SentinelMixin",
        "UUIDPrimaryKey",
        "UUIDv6PrimaryKey",
        "UUIDv7PrimaryKey",
        "BigIntPrimaryKey",
        "IdentityPrimaryKey",
        "NanoIDPrimaryKey",
    } <= set(mixins.__all__)
    assert {
        "DEFAULT_ENCRYPTION_KEY_ENV",
        "DateTimeUTC",
        "GUID",
        "BigIntIdentity",
        "JsonB",
        "ORA_JSONB",
        "EncryptedString",
        "EncryptedText",
        "FernetBackend",
        "PasswordHash",
        "HashedPassword",
        "Bool",
        "Vector",
        "TOTPSecret",
        "TOTPProvider",
        "generate_totp_secret",
        "OneTimeCode",
        "HashedOneTimeCode",
        "generate_one_time_code",
        "FileObject",
        "FileObjectList",
        "StoredObject",
        "StorageBackend",
        "StorageRegistry",
        "storages",
        "get_default_encryption_key",
        "set_default_encryption_key",
    } <= set(types.__all__)
    assert hasattr(encrypted_string, "PGCryptoBackend")
    assert hasattr(password_hash_base, "HashingBackend")


def test_repository_service_and_filter_exports() -> None:
    """Verify repository, mock repository, service, filter, and cache exports."""
    assert {
        "SQLAlchemyAsyncRepository",
        "SQLAlchemyAsyncSlugRepository",
        "SQLAlchemyAsyncQueryRepository",
        "SQLAlchemySyncRepository",
        "SQLAlchemySyncSlugRepository",
        "SQLAlchemySyncQueryRepository",
    } <= set(repository.__all__)
    assert {
        "SQLAlchemyAsyncMockRepository",
        "SQLAlchemyAsyncMockSlugRepository",
        "SQLAlchemySyncMockRepository",
        "SQLAlchemySyncMockSlugRepository",
    } <= set(repo_memory.__all__)
    assert {
        "SQLAlchemyAsyncRepositoryService",
        "SQLAlchemyAsyncRepositoryReadService",
        "SQLAlchemyAsyncQueryService",
        "SQLAlchemySyncRepositoryService",
        "SQLAlchemySyncRepositoryReadService",
        "SQLAlchemySyncQueryService",
        "CursorPagination",
        "OffsetPagination",
        "SchemaDumpConfig",
        "schema_dump",
        "is_dict",
        "is_dict_with_field",
        "is_dict_without_field",
    } <= set(service.__all__)
    assert hasattr(service, "ServiceGroup")
    assert {
        "FilterTypes",
        "LimitOffsetFilter",
        "CursorFilter",
        "CursorKey",
        "OrderByFilter",
        "SearchFilter",
        "InCollectionFilter",
        "NotInCollectionFilter",
        "NotInSearchFilter",
        "BeforeAfterFilter",
        "OnBeforeAfterFilter",
        "NullFilter",
        "NotNullFilter",
        "ComparisonFilter",
        "ChoicesFilter",
        "BooleanFilter",
        "ExistsFilter",
        "NotExistsFilter",
        "RelationshipFilter",
        "FilterGroup",
        "FilterSet",
        "MultiFilter",
        "LIKE_ESCAPE_CHAR",
        "escape_like_value",
    } <= set(filters.__all__)
    assert {
        "DOGPILE_CACHE_INSTALLED",
        "NO_VALUE",
        "AsyncCacheRegionProtocol",
        "CacheConfig",
        "CacheManager",
        "NullRegion",
        "SyncCacheRegionProtocol",
        "default_deserializer",
        "default_serializer",
        "setup_cache_listeners",
    } <= set(cache.__all__)


def test_config_routing_operations_and_extension_exports() -> None:
    """Verify config, exception, routing, operations, Litestar extension, and retired CLI exports."""
    assert {
        "SQLAlchemyAsyncConfig",
        "SQLAlchemySyncConfig",
        "AlembicAsyncConfig",
        "AlembicSyncConfig",
        "AsyncSessionConfig",
        "SyncSessionConfig",
        "EngineConfig",
    } <= set(config.__all__)
    assert {
        "RepositoryError",
        "NotFoundError",
        "DuplicateKeyError",
        "IntegrityError",
        "ForeignKeyError",
        "MultipleResultsFoundError",
        "ImproperConfigurationError",
        "wrap_sqlalchemy_exception",
    } <= set(exceptions.__all__)
    assert hasattr(alembic, "commands")
    assert hasattr(alembic_commands, "AlembicCommandConfig")
    assert {
        "ChoiceField",
        "FieldNameType",
        "FilterConfig",
        "finalize_async_session",
        "finalize_sync_session",
        "finalize_sync_session_async",
        "should_commit_for_status",
    } <= set(dep_utils.__all__)
    assert {"decode_json", "encode_json"} <= set(ser_utils.__all__)
    assert {
        "MergeStatement",
        "OnConflictUpsert",
        "UpsertKind",
        "UpsertStrategy",
        "resolve_column_default",
        "resolve_upsert_strategy",
        "validate_identifier",
    } <= set(operations.__all__)
    assert {
        "RoutingAsyncSessionMaker",
        "RoutingSyncSessionMaker",
        "RoundRobinSelector",
        "RandomSelector",
        "dispose_session_maker_async",
        "dispose_session_maker_sync",
    } <= set(routing.__all__)
    assert not hasattr(routing.RoutingSyncSessionMaker, "sync_session_maker")
    assert routing_config.ReplicaConfig is routing_config.EngineConfig
    assert {"ReplicaConfig", "RoutingConfig", "RoutingStrategy"} <= set(routing_config.__all__)
    assert {
        "SQLAlchemyPlugin",
        "SQLAlchemyInitPlugin",
        "SQLAlchemySerializationPlugin",
        "SQLAlchemyAsyncConfig",
        "SQLAlchemySyncConfig",
        "SQLAlchemyDTO",
        "SQLAlchemyDTOConfig",
        "providers",
    } <= set(litestar.__all__)
    assert {
        "create_filter_dependencies",
        "create_service_dependencies",
        "create_service_provider",
    } <= set(litestar.providers.__all__)
    assert {"make-migrations", "shell", "show-config", "show-current-revision"} <= database_group.commands.keys()
    assert {"revision", "current", "create-database"}.isdisjoint(database_group.commands)


def test_filter_and_service_signatures() -> None:
    """Verify filter defaults, operators, FilterConfig keys, and sync service signatures."""
    search_filter = filters.SearchFilter(field_name="name", value="alice")
    assert search_filter.ignore_case is False
    assert search_filter.escape_wildcards is False
    assert filters.LIKE_ESCAPE_CHAR == "/"
    assert filters.escape_like_value("100%_done/ok") == "100/%/_done//ok"
    assert filters.OrderByFilter(field_name="name").nulls is None
    assert {
        "eq",
        "ne",
        "gt",
        "ge",
        "lt",
        "le",
        "in",
        "notin",
        "between",
        "like",
        "ilike",
        "startswith",
        "istartswith",
        "endswith",
        "iendswith",
        "dateeq",
    } == filters.VALID_OPERATORS
    assert {
        "id_filter",
        "id_field",
        "sort_field",
        "sort_fields",
        "sort_order",
        "sort_nulls",
        "filter_fields",
        "pagination_type",
        "pagination_size",
        "pagination_max_size",
        "pagination_cursor_secret",
        "pagination_cursor_ttl",
        "pagination_cursor_encrypted",
        "search",
        "search_ignore_case",
        "search_escape_wildcards",
        "created_at",
        "updated_at",
        "not_in_fields",
        "in_fields",
        "boolean_fields",
        "choice_fields",
        "alias_generator",
    } == set(dep_utils.FilterConfig.__annotations__)
    read_get_params = inspect.signature(service.SQLAlchemyAsyncRepositoryReadService[Any, Any].get).parameters
    assert "with_for_update" not in read_get_params
    assert "with_for_update" in inspect.signature(repository.SQLAlchemyAsyncRepository[Any].get).parameters
    sync_create_params = inspect.signature(service.SQLAlchemySyncRepositoryService[Any, Any].create).parameters
    assert "data" in sync_create_params
    assert all(p.kind != inspect.Parameter.VAR_KEYWORD for p in sync_create_params.values())
    sync_update_params = inspect.signature(service.SQLAlchemySyncRepositoryService[Any, Any].update).parameters
    assert {"data", "item_id"} <= set(sync_update_params)
    assert all(p.kind != inspect.Parameter.VAR_KEYWORD for p in sync_update_params.values())
    assert all(
        callable(getattr(operations.OnConflictUpsert, name))
        for name in ("create_upsert_many", "create_merge_many", "create_insert_or_update_many")
    )


@pytest.mark.parametrize(
    ("target_cls", "method_name"),
    [
        (service.SQLAlchemyAsyncRepositoryReadService, "get_one"),
        (service.SQLAlchemyAsyncRepositoryReadService, "get_one_or_none"),
        (service.SQLAlchemyAsyncRepositoryService, "update"),
        (service.SQLAlchemyAsyncRepositoryService, "upsert"),
        (service.SQLAlchemyAsyncRepositoryService, "get_or_upsert"),
        (service.SQLAlchemyAsyncRepositoryService, "get_and_update"),
    ],
)
def test_locking_parameter_supported(target_cls: type[Any], method_name: str) -> None:
    """Verify repository read/write service methods expose with_for_update."""
    assert "with_for_update" in inspect.signature(getattr(target_cls, method_name)).parameters


@pytest.mark.parametrize(
    "target_cls",
    [
        repository.SQLAlchemyAsyncRepository[Any],
        repository.SQLAlchemySyncRepository[Any],
        service.SQLAlchemyAsyncRepositoryService[Any, Any],
        service.SQLAlchemySyncRepositoryService[Any, Any],
    ],
)
def test_upsert_many_defaults(target_cls: type[Any]) -> None:
    """Verify upsert_many defaults for no_merge and chunk_size across repos and services."""
    params = inspect.signature(target_cls.upsert_many).parameters
    assert params["no_merge"].default is False
    assert params["chunk_size"].default is None


def test_litestar_exception_handler_and_nullable_store_columns() -> None:
    """Verify RepositoryError registration with int status keys and nullable expires_at columns."""

    def custom_500_handler(request: Any, exc: Exception) -> Any:
        return None

    cfg = litestar.SQLAlchemyAsyncConfig(connection_string="sqlite+aiosqlite:///:memory:")
    app: Any = Litestar(
        route_handlers=[],
        plugins=[litestar.SQLAlchemyPlugin(config=cfg)],
        exception_handlers={500: custom_500_handler},
    )
    assert callable(litestar_exc_handler.ConflictError)
    assert app.exception_handlers.get(exceptions.RepositoryError) is litestar_exc_handler.exception_to_http_response
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SAWarning)
        assert litestar_store.StoreModelMixin.expires_at.column.nullable is True
        assert litestar_session.SessionModelMixin.expires_at.column.nullable is True


def test_providers_mock_repo_and_jsonl_fixtures(tmp_path: Path) -> None:
    """Verify read/query service providers, MockDialect, MultipleResultsFoundError, and JSONL fixtures."""

    class ContractItem(base.UUIDBase):
        __tablename__ = "aa_contract_item"

        name: Mapped[str] = mapped_column()

    class ContractReadService(service.SQLAlchemyAsyncRepositoryReadService[ContractItem]):
        pass

    class ContractMockRepo(repo_memory.SQLAlchemyAsyncMockRepository[ContractItem]):
        model_type = ContractItem

    assert callable(litestar.providers.create_service_provider(ContractReadService))
    assert "svc" in litestar.providers.create_service_dependencies(ContractReadService, key="svc")
    query_svc = cast("Any", service.SQLAlchemyAsyncQueryService)
    assert callable(cast("object", litestar.providers.create_service_provider(query_svc)))
    assert "svc" in litestar.providers.create_service_dependencies(query_svc, key="svc")

    with pytest.raises(exceptions.ImproperConfigurationError, match="not supported for query services"):
        litestar.providers.create_service_provider(query_svc, load=[])

    assert issubclass(repo_memory_base.MockDialect, sa_default.DefaultDialect)
    assert repo_memory_base.MockDialect().name == "mock"

    async def _run_async_checks() -> None:
        repo_memory.SQLAlchemyAsyncMockRepository.__database_clear__()
        mock_repo = ContractMockRepo(session=MagicMock(spec=AsyncSession))
        await mock_repo.add(ContractItem(name="dup"))
        await mock_repo.add(ContractItem(name="dup"))
        with pytest.raises(exceptions.MultipleResultsFoundError, match="Multiple"):
            await mock_repo.get_one_or_none(name="dup")

        written = await aa_fixtures.write_fixture_async(
            tmp_path,
            "async_items",
            [{"name": "a"}, {"name": "b"}],
            file_format="jsonl",
            max_records=1,
        )
        assert len(written) == 2
        batches = [batch async for batch in aa_fixtures.iter_fixture_async(tmp_path, "async_items", batch_size=1)]
        assert len(batches) == 2

    asyncio.run(_run_async_checks())

    written_sync = aa_fixtures.write_fixture_sync(
        tmp_path,
        "sync_items",
        [{"name": "x"}, {"name": "y"}],
        file_format="jsonl",
    )
    assert len(written_sync) == 1
    assert len(aa_fixtures.open_fixture_sync(tmp_path, "sync_items")) == 2
    assert len(list(aa_fixtures.iter_fixture_sync(tmp_path, "sync_items", batch_size=1))) == 2


def test_113rc1_config_routing_and_repr_contracts() -> None:
    """Verify 1.13.0rc1 config options, routing guards, deprecation warnings, and secret-safe reprs."""
    assert "AuditColumnsIndexed" in litestar_mixins.__all__
    assert issubclass(mixins.AuditColumnsIndexed, mixins.AuditColumns)
    assert types.DEFAULT_ENCRYPTION_KEY_ENV == "ADVANCED_ALCHEMY_ENCRYPTION_KEY"
    assert {"DEFAULT_ENCRYPTION_KEY_ENV", "get_default_encryption_key", "set_default_encryption_key"} <= set(
        litestar_types.__all__
    )
    assert callable(config.SQLAlchemyAsyncConfig.from_env)
    assert callable(config.SQLAlchemyAsyncConfig.from_pyproject)
    assert callable(config.SQLAlchemySyncConfig.from_env)
    assert callable(config.SQLAlchemySyncConfig.from_pyproject)
    assert "close_resets_only" in config_common.GenericSessionConfig.__dataclass_fields__
    assert (
        inspect.signature(config.SQLAlchemyAsyncConfig.__init__).parameters["encryption_key"].kind
        is inspect.Parameter.KEYWORD_ONLY
    )
    assert repository.SQLAlchemyAsyncRepository.prefer_any_dialects == ("postgresql", "cockroachdb", "duckdb")
    assert repository.SQLAlchemySyncRepository.prefer_any_dialects == ("postgresql", "cockroachdb", "duckdb")
    assert repr(types.Bool()) == "Bool()"

    enc_key = "contract-test-encryption-key"
    assert enc_key not in repr(types.EncryptedString(key=enc_key))
    cfg = config.SQLAlchemyAsyncConfig(
        connection_string="postgresql+asyncpg://app:pw-secret@localhost:5432/db",
        encryption_key=enc_key,
    )
    assert "pw-secret" not in repr(cfg)
    assert enc_key not in repr(cfg)

    class CustomSyncSession(Session):
        pass

    routing_conflict = config.SQLAlchemyAsyncConfig(
        routing_config=routing_config.RoutingConfig(engines={"default": ["sqlite+aiosqlite:///:memory:"]}),
        session_config=config.AsyncSessionConfig(sync_session_class=CustomSyncSession),
    )
    with pytest.raises(exceptions.ImproperConfigurationError, match="sync_session_class"):
        routing_conflict.create_session_maker()

    stored = types.StoredObject(backend="unregistered-contract")
    assert stored.storage_key == "unregistered-contract"
    assert "unregistered-contract" in repr(stored)

    with pytest.warns(DeprecationWarning, match="primary_connection_string"):
        routing_config.RoutingConfig(primary_connection_string="sqlite:///:memory:")
    with pytest.warns(DeprecationWarning, match="read_replicas"):
        routing_config.RoutingConfig(read_replicas=["sqlite:///:memory:"])
    with pytest.warns(DeprecationWarning, match="SentinelKwargs"):
        _ = sentinel_mixin.SentinelKwargs
    with warnings.catch_warnings(record=True) as first_warn:
        warnings.simplefilter("always")
        _ = litestar_filters.OrderBy
    with warnings.catch_warnings(record=True) as second_warn:
        warnings.simplefilter("always")
        _ = litestar_filters.OrderBy
    assert any(issubclass(item.category, DeprecationWarning) for item in first_warn)
    assert any(issubclass(item.category, DeprecationWarning) for item in second_warn)


def test_encryption_secret_key_fallback_and_totp_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify EncryptedString falls back to SECRET_KEY and TOTPSecret disables that fallback.

    When pyotp is absent, TOTPSecret cannot be instantiated to exercise decryption at runtime,
    so the class flag _allow_secret_key_fallback is checked directly alongside MissingDependencyError.
    """
    monkeypatch.delenv("ADVANCED_ALCHEMY_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("SECRET_KEY", "contract-secret-a")
    encrypted_string.set_default_encryption_key(None)
    dialect = sa_default.DefaultDialect()

    ciphertext = types.EncryptedString().process_bind_param("sensitive-value", dialect)
    assert ciphertext is not None and ciphertext != "sensitive-value"
    assert types.EncryptedString().process_result_value(ciphertext, dialect) == "sensitive-value"

    monkeypatch.setenv("SECRET_KEY", "contract-secret-b")
    with pytest.raises(InvalidToken):
        types.EncryptedString().process_result_value(ciphertext, dialect)

    assert "key_env" in inspect.signature(types.TOTPSecret.__init__).parameters
    assert aa_totp.TOTPSecret._allow_secret_key_fallback is False  # pyright: ignore[reportPrivateUsage]
    if importlib.util.find_spec("pyotp") is not None:
        enc_key = "contract-test-encryption-key"
        assert enc_key not in repr(types.TOTPSecret(key=enc_key))
    else:
        with pytest.raises(exceptions.MissingDependencyError, match="pyotp"):
            types.TOTPSecret()


def test_113rc1_oracle_guid_datetime_and_merge_contracts() -> None:
    """Verify Oracle GUID, DateTimeUTC validation, MergeStatement flags, and CockroachDB rejection."""
    oracle = sa_default.DefaultDialect()
    oracle.name = "oracle"
    assert str(aa_guid.GUID(binary=True).load_dialect_impl(oracle)) == "RAW"
    assert str(aa_guid.GUID(binary=False).load_dialect_impl(oracle)) == "CHAR(32)"
    assert repr(aa_guid.GUID(binary=False)) == "GUID(binary=False)"
    assert repr(aa_datetime.DateTimeUTC(fsp=6)) == "DateTimeUTC(fsp=6, timezone=True)"
    with pytest.raises(ValueError, match="fsp"):
        aa_datetime.DateTimeUTC(fsp=7)

    assert operations.MergeStatement.is_dml is True
    assert operations.MergeStatement.inherit_cache is False
    table = Table("items", MetaData(), Column("id", String, primary_key=True), Column("name", String))
    with pytest.raises(NotImplementedError, match="cockroachdb"):
        operations.OnConflictUpsert.create_merge_upsert(
            table=table,
            values={"id": "1", "name": "a"},
            conflict_columns=["id"],
            dialect_name="cockroachdb",
        )


@pytest.mark.parametrize(("dim", "expected_sql"), [(3, "FLOAT[3]"), (None, "FLOAT[]")])
def test_duckdb_vector_contract(dim: int | None, expected_sql: str) -> None:
    """Verify DuckDB Vector DDL compilation for bounded and unbounded dimensions."""
    duckdb = sa_default.DefaultDialect()
    duckdb.name = "duckdb"
    assert str(types.Vector(dim).load_dialect_impl(duckdb)) == expected_sql


@pytest.mark.parametrize("bad_dim", [0, -1, False, True])
def test_vector_rejects_invalid_dim(bad_dim: int | bool) -> None:
    """Verify Vector rejects non-positive and boolean dimensions."""
    with pytest.raises(ValueError, match="positive integer or None"):
        types.Vector(bad_dim)


def test_repository_exists_executes_limit_one() -> None:
    """Verify SQLAlchemyAsyncRepository.exists compiles SQL with LIMIT 1 via the public seam."""

    class ExistsItem(base.UUIDBase):
        __tablename__ = "aa_exists_item"

        name: Mapped[str] = mapped_column()

    class ExistsRepo(repository.SQLAlchemyAsyncRepository[ExistsItem]):
        model_type = ExistsItem

    async def _run() -> list[tuple[str, Any]]:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        captured: list[tuple[str, Any]] = []
        try:
            async with engine.begin() as conn:
                await conn.run_sync(base.UUIDBase.metadata.create_all)

            @event.listens_for(engine.sync_engine, "before_cursor_execute")
            def _capture(
                conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool
            ) -> None:
                captured.append((statement, parameters))

            async with async_sessionmaker(engine)() as session:
                repo = ExistsRepo(session=session)
                await repo.add(ExistsItem(name="a"))
                await session.commit()
                captured.clear()
                assert await repo.exists(name="a") is True
                assert await repo.exists(name="missing") is False
            return captured
        finally:
            await engine.dispose()

    statements = asyncio.run(_run())
    assert len(statements) == 2
    assert "LIMIT ?" in statements[0][0].upper()
    assert statements[0][1] == ("a", 1, 0)


def test_cursor_filter_and_cursor_pagination_round_trip() -> None:
    """Verify CursorFilter, CursorKey, and CursorPagination paginate across pages on SQLite."""

    class CursorItem(base.UUIDBase):
        __tablename__ = "aa_cursor_item"

        name: Mapped[str] = mapped_column()

    class CursorRepo(repository.SQLAlchemyAsyncRepository[CursorItem]):
        model_type = CursorItem

    class CursorService(service.SQLAlchemyAsyncRepositoryService[CursorItem]):
        repository_type = CursorRepo

    async def _run() -> tuple[service.CursorPagination[CursorItem], service.CursorPagination[CursorItem]]:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(base.UUIDBase.metadata.create_all)
            async with async_sessionmaker(engine)() as session:
                svc = CursorService(session=session)
                await svc.create_many([{"name": "a"}, {"name": "b"}, {"name": "c"}], auto_commit=True)
                f1 = filters.CursorFilter(keys=(filters.CursorKey("name"),), limit=2)
                page1 = cast(
                    "service.CursorPagination[CursorItem]",
                    svc.to_schema(await svc.get_many(f1), filters=[f1]),
                )
                f2 = filters.CursorFilter(keys=(filters.CursorKey("name"),), limit=2, cursor=page1.next_cursor)
                page2 = cast(
                    "service.CursorPagination[CursorItem]",
                    svc.to_schema(await svc.get_many(f2), filters=[f2]),
                )
                return page1, page2
        finally:
            await engine.dispose()

    page1, page2 = asyncio.run(_run())
    assert isinstance(page1, service.CursorPagination)
    assert [item.name for item in page1.items] == ["a", "b"]
    assert page1.has_next is True and page1.has_previous is False and page1.next_cursor is not None
    assert [item.name for item in page2.items] == ["c"]
    assert page2.has_next is False and page2.has_previous is True


@pytest.mark.parametrize(
    "sa_exc",
    [
        OperationalError("SELECT 1", {}, Exception("conn lost")),
        StatementError("bad param", "SELECT 1", {}, Exception("bad")),
    ],
)
def test_statement_error_maps_to_repository_error(sa_exc: StatementError) -> None:
    """Verify non-integrity StatementError subclasses raise RepositoryError rather than IntegrityError."""
    with pytest.raises(exceptions.RepositoryError) as exc_info, exceptions.wrap_sqlalchemy_exception():
        raise sa_exc
    assert not isinstance(exc_info.value, exceptions.IntegrityError)


def test_dataclass_to_schema_and_exists_error_propagation() -> None:
    """Verify stdlib dataclass conversion in ResultConverter.to_schema and ExistsFilter error propagation."""

    @dataclasses.dataclass(frozen=True)
    class ItemRead:
        name: str

    converter = service_util.ResultConverter()
    assert converter.to_schema({"name": "widget"}, schema_type=ItemRead) == ItemRead(name="widget")

    exists_filter = filters.ExistsFilter(values=[cast("Any", True)])
    with pytest.raises(AttributeError):
        exists_filter.get_exists_clause(cast("Any", object))
