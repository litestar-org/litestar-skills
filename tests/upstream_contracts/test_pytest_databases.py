"""Upstream API contract tests for pytest-databases 0.20.0b3."""

from __future__ import annotations

import ast
import importlib
import importlib.util
import inspect
from dataclasses import fields
from importlib.metadata import entry_points, version
from pathlib import Path
from typing import get_args

import pytest
import pytest_databases._service as core_service
import pytest_databases.docker as docker_pkg
import pytest_databases.embedded as embedded_pkg
from packaging.version import Version
from pytest_databases._service import DockerService
from pytest_databases.docker import (
    azure_blob,
    bigquery,
    cockroachdb,
    dolt,
    elastic_search,
    floci,
    gizmosql,
    hardcharger,
    mariadb,
    minio,
    mongodb,
    mssql,
    mysql,
    oracle,
    postgres,
    redis,
    rustfs,
    spanner,
    teradata,
    valkey,
    yugabyte,
)
from pytest_databases.embedded import postgres as embedded_postgres
from pytest_databases.helpers import (
    get_xdist_worker_count,
    get_xdist_worker_id,
    get_xdist_worker_num,
)
from pytest_databases.types import PostgresXdistIsolationLevel, ServiceContainer, XdistIsolationLevel

EXPECTED_DOCKER_MODULES = (
    "azure_blob",
    "bigquery",
    "cloudflare",
    "cockroachdb",
    "db2",
    "dolt",
    "doltgres",
    "elastic_search",
    "floci",
    "gizmosql",
    "hardcharger",
    "localstack",
    "mariadb",
    "minio",
    "mongodb",
    "mssql",
    "mysql",
    "oracle",
    "postgres",
    "pubsub",
    "rabbitmq",
    "redis",
    "redpanda",
    "rustfs",
    "snowflake",
    "spanner",
    "sqlanywhere",
    "sybase",
    "teradata",
    "valkey",
    "yugabyte",
)

FORBIDDEN_CLIENT_IMPORTS = frozenset(
    {
        "adbc_driver_flightsql",
        "azure",
        "boto3",
        "elasticsearch",
        "elasticsearch7",
        "google",
        "oracledb",
        "psycopg",
        "psycopg2",
        "pymongo",
        "pymysql",
        "redis",
        "valkey",
    }
)


def _ast_top_level_imports(module_name: str) -> set[str]:
    """Return top-level imported root module names for a module via AST."""
    spec = importlib.util.find_spec(module_name)
    assert spec is not None
    assert spec.origin is not None
    tree = ast.parse(Path(spec.origin).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module.split(".")[0])
    return imported


def test_pytest_databases_020_plugin_modules_and_core_hooks_contract() -> None:
    """Verify the 31 docker modules, embedded.postgres, and core entry-point hooks in 0.20.0b3."""
    assert Version(version("pytest-databases")) == Version("0.20.0b3")
    docker_dir = Path(docker_pkg.__file__).parent
    actual_modules = {p.stem for p in docker_dir.glob("*.py") if p.stem != "__init__"}
    assert actual_modules == set(EXPECTED_DOCKER_MODULES)

    embedded_dir = Path(embedded_pkg.__file__).parent
    assert (embedded_dir / "postgres.py").is_file()

    pytest11_eps = [ep for ep in entry_points(group="pytest11") if ep.name == "pytest_databases"]
    assert len(pytest11_eps) == 1
    assert pytest11_eps[0].value == "pytest_databases._service"
    assert hasattr(core_service, "docker_client")
    assert hasattr(core_service, "docker_service")
    assert hasattr(core_service, "pytest_sessionfinish")


@pytest.mark.parametrize(
    "module_name",
    [*(f"pytest_databases.docker.{mod}" for mod in EXPECTED_DOCKER_MODULES), "pytest_databases.embedded.postgres"],
)
def test_pytest_databases_020_modules_are_clientless(module_name: str) -> None:
    """Verify all 32 docker and embedded plugin modules import cleanly without driver extras."""
    imports = _ast_top_level_imports(module_name)
    assert imports.isdisjoint(FORBIDDEN_CLIENT_IMPORTS)
    assert importlib.import_module(module_name) is not None


def test_pytest_databases_020_postgres_provider_and_xdist_contract() -> None:
    """Verify DockerService, xdist isolation levels, AlloyDB Omni 18, and provide_postgres_service."""
    assert "host_port" in inspect.signature(DockerService.run).parameters
    assert set(get_args(XdistIsolationLevel)) == {"database", "server"}
    assert set(get_args(PostgresXdistIsolationLevel)) == {"database", "server", "template"}
    assert callable(get_xdist_worker_id)
    assert callable(get_xdist_worker_num)
    assert callable(get_xdist_worker_count)
    assert get_xdist_worker_count() >= 0
    assert (get_xdist_worker_id() is None) == (get_xdist_worker_num() is None)

    assert callable(postgres.provide_postgres_service)
    assert callable(postgres.provide_external_postgres_service)
    assert not hasattr(postgres, "run_postgres_service")
    assert hasattr(postgres, "alloydb_omni_18_service")
    assert hasattr(postgres, "alloydb_omni_18_connection")
    assert hasattr(postgres, "alloydb_omni_18_port")
    assert hasattr(postgres, "xdist_postgres_isolation_level")
    assert inspect.unwrap(postgres.postgres_image)() == "postgres:18"
    assert inspect.unwrap(postgres.pgvector_image)() == "pgvector/pgvector:pg18"
    assert inspect.unwrap(postgres.paradedb_image)() == "paradedb/paradedb:latest-pg18"
    assert inspect.unwrap(postgres.alloydb_omni_image)() == "gcr.io/alloydb-omni/alloydbomni:18"
    assert {f.name for f in fields(embedded_postgres.EmbeddedPostgresService)} >= {
        "host",
        "port",
        "user",
        "database",
        "data_dir",
        "process",
        "password",
    }


def test_pytest_databases_020_service_modules_contract() -> None:
    """Verify key service classes and fixtures across 0.20.0b3 docker modules."""
    assert issubclass(postgres.PostgresService, ServiceContainer)
    assert {f.name for f in fields(postgres.PostgresService)} >= {
        "host",
        "port",
        "container",
        "database",
        "user",
        "password",
    }

    assert issubclass(oracle.OracleService, ServiceContainer)
    assert hasattr(oracle, "oracle_service")
    assert hasattr(oracle, "oracle_18c_service")
    assert hasattr(oracle, "oracle_23ai_service")
    assert hasattr(oracle, "oracle_26ai_service")
    assert hasattr(oracle, "oracle_adb_service")

    assert hasattr(floci, "floci_aws_service")
    assert hasattr(floci, "floci_gcp_service")
    assert hasattr(floci, "floci_az_service")
    assert hasattr(floci, "floci_oci_service")
    assert hasattr(hardcharger, "hardcharger_service")
    assert hasattr(teradata, "teradata_service")

    assert issubclass(cockroachdb.CockroachDBService, ServiceContainer)
    assert issubclass(mysql.MySQLService, ServiceContainer)
    assert issubclass(mariadb.MariaDBService, ServiceContainer)
    assert issubclass(dolt.DoltService, ServiceContainer)
    assert issubclass(mssql.MSSQLService, ServiceContainer)
    assert issubclass(yugabyte.YugabyteService, ServiceContainer)
    assert issubclass(mongodb.MongoDBService, ServiceContainer)
    assert issubclass(minio.MinioService, ServiceContainer)
    assert issubclass(rustfs.RustfsService, ServiceContainer)
    assert issubclass(redis.RedisService, ServiceContainer)
    assert issubclass(valkey.ValkeyService, ServiceContainer)
    assert issubclass(elastic_search.ElasticsearchService, ServiceContainer)
    assert issubclass(bigquery.BigQueryService, ServiceContainer)
    assert issubclass(spanner.SpannerService, ServiceContainer)
    assert issubclass(gizmosql.GizmoSQLService, ServiceContainer)
    assert issubclass(azure_blob.AzureBlobService, ServiceContainer)
