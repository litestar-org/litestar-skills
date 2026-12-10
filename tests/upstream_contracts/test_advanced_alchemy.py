import asyncio
import dataclasses
import importlib.util
import inspect
import warnings
from importlib.metadata import version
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
from advanced_alchemy.config import routing as routing_config
from advanced_alchemy.extensions import litestar
from advanced_alchemy.extensions.litestar import exception_handler as litestar_exc_handler
from advanced_alchemy.extensions.litestar import filters as litestar_filters
from advanced_alchemy.extensions.litestar import mixins as litestar_mixins
from advanced_alchemy.extensions.litestar import types as litestar_types
from advanced_alchemy.extensions.litestar.cli import database_group
from advanced_alchemy.mixins import sentinel as sentinel_mixin
from advanced_alchemy.repository import memory as repo_memory
from advanced_alchemy.service import _util as service_util
from advanced_alchemy.types import encrypted_string
from advanced_alchemy.types.password_hash import base as password_hash_base
from advanced_alchemy.utils import dependencies as dep_utils
from advanced_alchemy.utils import fixtures as aa_fixtures
from advanced_alchemy.utils import serialization as ser_utils
from litestar import Litestar
from sqlalchemy.engine import default as sa_default
from sqlalchemy.exc import OperationalError, StatementError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column


def test_advanced_alchemy_111_public_api_contract() -> None:
    """Verify the documented Advanced Alchemy 1.13.0b5 public entrypoints."""
    assert version("advanced-alchemy") == "1.13.0b5"
    assert {
        "AdvancedDeclarativeBase",
        "BasicAttributes",
        "CommonTableAttributes",
        "DefaultBase",
        "ModelProtocol",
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
        "convention",
        "create_registry",
        "merge_table_arguments",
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
        "EncryptionBackend",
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
        "StorageBackendT",
        "StorageRegistry",
        "storages",
        "get_default_encryption_key",
        "set_default_encryption_key",
    } <= set(types.__all__)
    assert hasattr(encrypted_string, "PGCryptoBackend")
    assert hasattr(password_hash_base, "HashingBackend")
    assert {
        "SQLAlchemyAsyncRepository",
        "SQLAlchemyAsyncSlugRepository",
        "SQLAlchemyAsyncQueryRepository",
        "SQLAlchemySyncRepository",
        "SQLAlchemySyncSlugRepository",
        "SQLAlchemySyncQueryRepository",
        "LoadSpec",
        "OrderingPair",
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
        "OffsetPagination",
        "SchemaDumpConfig",
        "schema_dump",
        "is_dict",
        "is_dict_with_field",
        "is_dict_without_field",
        "is_dto_data",
        "is_msgspec_struct",
        "is_pydantic_model",
        "is_attrs_instance",
        "find_filter",
    } <= set(service.__all__)
    assert hasattr(service, "ServiceGroup")
    assert hasattr(service.SQLAlchemyAsyncRepositoryReadService, "get_or_none")
    assert hasattr(service.SQLAlchemySyncRepositoryReadService, "get_or_none")
    assert hasattr(repository.SQLAlchemyAsyncRepository, "get_or_none")
    assert hasattr(repository.SQLAlchemySyncRepository, "get_or_none")
    assert {
        "FilterTypes",
        "StatementFilter",
        "PaginationFilter",
        "InAnyFilter",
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
        "FilterMap",
        "LogicalOperatorMap",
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
        "AdvancedAlchemyError",
        "RepositoryError",
        "NotFoundError",
        "DuplicateKeyError",
        "IntegrityError",
        "ForeignKeyError",
        "MultipleResultsFoundError",
        "ImproperConfigurationError",
        "MissingDependencyError",
        "SerializationError",
        "ErrorMessages",
        "wrap_sqlalchemy_exception",
    } <= set(exceptions.__all__)
    assert hasattr(exceptions, "InvalidRequestError")
    assert hasattr(alembic_commands, "AlembicCommands")
    assert hasattr(alembic_commands, "AlembicCommandConfig")
    assert hasattr(alembic, "commands")
    assert {
        "ChoiceField",
        "DependencyCache",
        "FieldNameType",
        "FilterConfig",
        "finalize_async_session",
        "finalize_sync_session",
        "finalize_sync_session_async",
        "resolve_filter_aliases",
        "should_commit_for_status",
    } <= set(dep_utils.__all__)
    assert {
        "SchemaDumpConfig",
        "decode_json",
        "encode_json",
    } <= set(ser_utils.__all__)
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
    try:
        from advanced_alchemy.extensions import fastapi

        assert {
            "AdvancedAlchemy",
            "assign_cli_group",
            "providers",
        } <= set(fastapi.__all__)
        assert {
            "provide_filters",
            "provide_service",
        } <= set(fastapi.providers.__all__)
    except ImportError:
        pass

    try:
        from advanced_alchemy.extensions import flask

        assert {"AdvancedAlchemy", "FlaskServiceMixin"} <= set(flask.__all__)
    except ImportError:
        pass

    try:
        from advanced_alchemy.extensions import sanic

        assert "AdvancedAlchemy" in sanic.__all__
    except ImportError:
        pass

    try:
        from advanced_alchemy.extensions import starlette

        assert "AdvancedAlchemy" in starlette.__all__
    except ImportError:
        pass
    assert {"make-migrations", "shell", "show-config", "show-current-revision"} <= database_group.commands.keys()
    assert {"revision", "current", "create-database"}.isdisjoint(database_group.commands)


def test_advanced_alchemy_filter_and_service_behavioral_contracts() -> None:
    """Verify filter defaults, operators, FilterConfig keys, and service signatures."""
    search_filter = filters.SearchFilter(field_name="name", value="alice")
    assert search_filter.ignore_case is False
    assert search_filter.escape_wildcards is False
    assert filters.LIKE_ESCAPE_CHAR == "/"
    assert filters.escape_like_value("100%_done/ok") == "100/%/_done//ok"
    assert set(filters.SearchFilter.__dataclass_fields__) == {
        "field_name",
        "value",
        "ignore_case",
        "escape_wildcards",
    }
    order_by = filters.OrderByFilter(field_name="name")
    assert order_by.nulls is None
    assert set(filters.OrderByFilter.__dataclass_fields__) == {"field_name", "sort_order", "nulls"}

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

    service_get_params = inspect.signature(service.SQLAlchemyAsyncRepositoryReadService[Any, Any].get).parameters
    assert "with_for_update" not in service_get_params

    for method_name in ("get_one", "get_one_or_none"):
        params = inspect.signature(getattr(service.SQLAlchemyAsyncRepositoryReadService, method_name)).parameters
        assert "with_for_update" in params

    for method_name in ("update", "upsert", "get_or_upsert", "get_and_update"):
        params = inspect.signature(getattr(service.SQLAlchemyAsyncRepositoryService, method_name)).parameters
        assert "with_for_update" in params

    for target_cls in (
        repository.SQLAlchemyAsyncRepository[Any],
        repository.SQLAlchemySyncRepository[Any],
        service.SQLAlchemyAsyncRepositoryService[Any, Any],
        service.SQLAlchemySyncRepositoryService[Any, Any],
    ):
        upsert_many_params = inspect.signature(target_cls.upsert_many).parameters
        assert "no_merge" in upsert_many_params
        assert "chunk_size" in upsert_many_params
        assert upsert_many_params["no_merge"].default is False
        assert upsert_many_params["chunk_size"].default is None

    for bulk_method in ("create_upsert_many", "create_merge_many", "create_insert_or_update_many"):
        assert hasattr(operations.OnConflictUpsert, bulk_method)

    repo_get_params = inspect.signature(repository.SQLAlchemyAsyncRepository[Any].get).parameters
    assert "with_for_update" in repo_get_params

    sync_create_params = inspect.signature(service.SQLAlchemySyncRepositoryService[Any, Any].create).parameters
    assert "data" in sync_create_params
    assert all(p.kind != inspect.Parameter.VAR_KEYWORD for p in sync_create_params.values())

    sync_update_params = inspect.signature(service.SQLAlchemySyncRepositoryService[Any, Any].update).parameters
    assert "data" in sync_update_params
    assert "item_id" in sync_update_params
    assert all(p.kind != inspect.Parameter.VAR_KEYWORD for p in sync_update_params.values())


def test_advanced_alchemy_litestar_exception_handler_contract() -> None:
    """Verify SQLAlchemyInitPlugin exception handler registration and integer status-code key behavior."""
    assert hasattr(litestar_exc_handler, "exception_to_http_response")
    assert hasattr(litestar_exc_handler, "ConflictError")

    default_cfg = litestar.SQLAlchemyAsyncConfig(connection_string="sqlite+aiosqlite:///:memory:")
    default_app: Any = Litestar(route_handlers=[], plugins=[litestar.SQLAlchemyPlugin(config=default_cfg)])
    assert (
        default_app.exception_handlers.get(exceptions.RepositoryError)
        is litestar_exc_handler.exception_to_http_response
    )

    def custom_500_handler(request: Any, exc: Exception) -> Any:
        return None

    int_key_cfg = litestar.SQLAlchemyAsyncConfig(connection_string="sqlite+aiosqlite:///:memory:")
    int_key_app: Any = Litestar(
        route_handlers=[],
        plugins=[litestar.SQLAlchemyPlugin(config=int_key_cfg)],
        exception_handlers={500: custom_500_handler},
    )
    assert exceptions.RepositoryError in int_key_app.exception_handlers

    explicit_cfg = litestar.SQLAlchemyAsyncConfig(connection_string="sqlite+aiosqlite:///:memory:")
    explicit_app: Any = Litestar(
        route_handlers=[],
        plugins=[litestar.SQLAlchemyPlugin(config=explicit_cfg)],
        exception_handlers={
            500: custom_500_handler,
            exceptions.RepositoryError: litestar_exc_handler.exception_to_http_response,
        },
    )
    assert (
        explicit_app.exception_handlers.get(exceptions.RepositoryError)
        is litestar_exc_handler.exception_to_http_response
    )


def test_advanced_alchemy_113_providers_mock_and_fixtures_contract(tmp_path: Path) -> None:
    """Verify 1.13.0b5 query/read service providers, mock MultipleResultsFoundError, and JSONL fixture helpers."""

    class ContractItem(base.UUIDBase):
        __tablename__ = "aa_contract_item"

        name: Mapped[str] = mapped_column()

    class ContractReadService(service.SQLAlchemyAsyncRepositoryReadService[ContractItem]):
        pass

    class ContractSyncReadService(service.SQLAlchemySyncRepositoryReadService[ContractItem]):
        pass

    class ContractMockRepo(repo_memory.SQLAlchemyAsyncMockRepository[ContractItem]):
        model_type = ContractItem

    service_classes: tuple[Any, ...] = (
        ContractReadService,
        ContractSyncReadService,
        service.SQLAlchemyAsyncQueryService,
        service.SQLAlchemySyncQueryService,
    )
    for svc_cls in service_classes:
        assert callable(cast("object", litestar.providers.create_service_provider(svc_cls)))
        deps = litestar.providers.create_service_dependencies(svc_cls, key="svc")
        assert "svc" in deps

    query_svc_any: Any = service.SQLAlchemyAsyncQueryService
    with pytest.raises(exceptions.ImproperConfigurationError, match="not supported for query services"):
        litestar.providers.create_service_provider(query_svc_any, load=[])

    try:
        from advanced_alchemy.extensions import fastapi

        async_ext = fastapi.AdvancedAlchemy(
            config=fastapi.SQLAlchemyAsyncConfig(connection_string="sqlite+aiosqlite:///:memory:")
        )
        sync_ext = fastapi.AdvancedAlchemy(config=fastapi.SQLAlchemySyncConfig(connection_string="sqlite:///:memory:"))
        assert callable(cast("object", async_ext.provide_service(ContractReadService)))
        assert callable(cast("object", async_ext.provide_service(query_svc_any)))
        assert callable(cast("object", sync_ext.provide_service(ContractSyncReadService)))
        assert callable(cast("object", sync_ext.provide_service(cast("Any", service.SQLAlchemySyncQueryService))))
        with pytest.raises(exceptions.ImproperConfigurationError, match="not supported for query services"):
            async_ext.provide_service(query_svc_any, load=[])
    except ImportError:
        pass

    async def _check_mock_and_fixtures() -> None:
        repo_memory.SQLAlchemyAsyncMockRepository.__database_clear__()
        mock_repo = ContractMockRepo(session=MagicMock(spec=AsyncSession))
        await mock_repo.add(ContractItem(name="dup"))
        await mock_repo.add(ContractItem(name="dup"))
        with pytest.raises(exceptions.MultipleResultsFoundError):
            await mock_repo.get_one_or_none(name="dup")

        written_async = await aa_fixtures.write_fixture_async(
            tmp_path,
            "async_items",
            [{"name": "a"}, {"name": "b"}],
            file_format="jsonl",
            max_records=1,
        )
        assert len(written_async) == 2
        async_batches = [batch async for batch in aa_fixtures.iter_fixture_async(tmp_path, "async_items", batch_size=1)]
        assert len(async_batches) == 2

    asyncio.run(_check_mock_and_fixtures())

    written_sync = aa_fixtures.write_fixture_sync(
        tmp_path,
        "sync_items",
        [{"name": "x"}, {"name": "y"}],
        file_format="jsonl",
    )
    assert len(written_sync) == 1
    assert len(aa_fixtures.open_fixture_sync(tmp_path, "sync_items")) == 2
    sync_batches = list(aa_fixtures.iter_fixture_sync(tmp_path, "sync_items", batch_size=1))
    assert len(sync_batches) == 2


def test_advanced_alchemy_1130b5_exports_and_lifecycle_contracts() -> None:
    """Verify 1.13.0b5 config loaders, mixins, encryption exports, routing, and type contracts."""
    assert "AuditColumnsIndexed" in litestar_mixins.__all__
    assert issubclass(mixins.AuditColumnsIndexed, mixins.AuditColumns)
    assert types.DEFAULT_ENCRYPTION_KEY_ENV == "ADVANCED_ALCHEMY_ENCRYPTION_KEY"
    assert {
        "DEFAULT_ENCRYPTION_KEY_ENV",
        "get_default_encryption_key",
        "set_default_encryption_key",
    } <= set(litestar_types.__all__)
    assert callable(config.SQLAlchemyAsyncConfig.from_env)
    assert callable(config.SQLAlchemyAsyncConfig.from_pyproject)
    assert callable(config.SQLAlchemySyncConfig.from_env)
    assert callable(config.SQLAlchemySyncConfig.from_pyproject)
    assert not hasattr(routing.RoutingSyncSessionMaker, "sync_session_maker")
    assert repository.SQLAlchemyAsyncRepository.prefer_any_dialects == ("postgresql", "cockroachdb", "duckdb")
    assert repository.SQLAlchemySyncRepository.prefer_any_dialects == ("postgresql", "cockroachdb", "duckdb")
    assert repr(types.Bool()) == "Bool()"

    enc_key_value = "contract-test-encryption-key"
    assert enc_key_value not in repr(types.EncryptedString(key=enc_key_value))
    assert "key_env" in inspect.signature(types.TOTPSecret.__init__).parameters
    if importlib.util.find_spec("pyotp") is not None:
        assert enc_key_value not in repr(types.TOTPSecret(key=enc_key_value))
    else:
        assert "key=" not in inspect.getsource(types.TOTPSecret.__repr__)
    cfg = config.SQLAlchemyAsyncConfig(
        connection_string="postgresql+asyncpg://app:pw-secret@localhost:5432/db",
        encryption_key=enc_key_value,
    )
    cfg_repr = repr(cfg)
    assert "pw-secret" not in cfg_repr
    assert enc_key_value not in cfg_repr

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


@pytest.mark.parametrize(("dim", "expected_sql"), [(3, "FLOAT[3]"), (None, "FLOAT[]")])
def test_advanced_alchemy_1130b5_duckdb_vector_contract(dim: int | None, expected_sql: str) -> None:
    """Verify DuckDB Vector DDL compilation for bounded and unbounded dimensions."""
    dialect = sa_default.DefaultDialect()
    dialect.name = "duckdb"
    assert str(types.Vector(dim).load_dialect_impl(dialect)) == expected_sql


@pytest.mark.parametrize("bad_dim", [0, -1, False, True])
def test_advanced_alchemy_1130b5_vector_rejects_invalid_dim(bad_dim: int | bool) -> None:
    """Verify Vector rejects non-positive and boolean dimensions."""
    with pytest.raises(ValueError, match="positive integer or None"):
        types.Vector(bad_dim)


@pytest.mark.parametrize(
    "sa_exc",
    [
        OperationalError("SELECT 1", {}, Exception("conn lost")),
        StatementError("bad param", "SELECT 1", {}, Exception("bad")),
    ],
)
def test_advanced_alchemy_1130b5_statement_error_maps_to_repository_error(sa_exc: StatementError) -> None:
    """Verify non-integrity StatementError subclasses raise RepositoryError rather than IntegrityError."""
    with pytest.raises(exceptions.RepositoryError) as exc_info, exceptions.wrap_sqlalchemy_exception():
        raise sa_exc
    assert not isinstance(exc_info.value, exceptions.IntegrityError)


def test_advanced_alchemy_1130b5_dataclass_to_schema_and_exists_error() -> None:
    """Verify stdlib dataclass conversion in ResultConverter.to_schema and ExistsFilter error propagation."""

    @dataclasses.dataclass(frozen=True)
    class ItemRead:
        name: str

    converter = service_util.ResultConverter()
    converted = converter.to_schema({"name": "widget"}, schema_type=ItemRead)
    assert converted == ItemRead(name="widget")

    exists_filter = filters.ExistsFilter(values=[cast("Any", True)])
    with pytest.raises(AttributeError):
        exists_filter.get_exists_clause(cast("Any", object))
