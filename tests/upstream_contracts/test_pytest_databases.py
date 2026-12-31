"""Upstream contract verification for pytest-databases."""

from __future__ import annotations

import ast
import importlib
import importlib.util
import inspect
from dataclasses import fields
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, get_args

import pytest
import pytest_databases as top_level
import pytest_databases._service as core_service
import pytest_databases.docker as docker_pkg
import pytest_databases.embedded as embedded_pkg
import pytest_databases.types as core_types
from pytest_databases import ServiceReadinessTimeoutError
from pytest_databases._service import ContainerService, DockerService
from pytest_databases.docker import (
    azure_blob,
    bigquery,
    cockroachdb,
    dolt,
    elastic_search,
    floci,
    garage,
    gizmosql,
    hardcharger,
    maildotnull,
    mailpit,
    mariadb,
    minio,
    mongodb,
    mssql,
    mysql,
    oracle,
    pgbouncer,
    postgres,
    redis,
    rustfs,
    seaweedfs,
    spanner,
    sqlanywhere,
    teradata,
    valkey,
    yugabyte,
)
from pytest_databases.embedded import duckdb as embedded_duckdb
from pytest_databases.embedded import postgres as embedded_postgres
from pytest_databases.embedded import sqlite as embedded_sqlite
from pytest_databases.helpers import (
    S3ServiceSupport,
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
    "garage",
    "gizmosql",
    "hardcharger",
    "localstack",
    "maildotnull",
    "mailpit",
    "mariadb",
    "minio",
    "mongodb",
    "mssql",
    "mysql",
    "oracle",
    "pgbouncer",
    "postgres",
    "pubsub",
    "rabbitmq",
    "redis",
    "redpanda",
    "rustfs",
    "seaweedfs",
    "snowflake",
    "spanner",
    "sqlanywhere",
    "sybase",
    "teradata",
    "valkey",
    "yugabyte",
)
EXPECTED_EMBEDDED_MODULES = ("duckdb", "postgres", "sqlite")
FORBIDDEN_CLIENT_IMPORTS = frozenset(
    {
        "adbc_driver_flightsql",
        "azure",
        "boto3",
        "duckdb",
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
    """Return top-level imported root module names for a module via AST.

    Uses ast.parse because optional driver packages (such as psycopg, duckdb, and oracledb)
    are installed in this validation environment, so runtime import alone cannot detect a
    leaked top-level driver import.
    """
    spec = importlib.util.find_spec(module_name)
    assert spec is not None and spec.origin is not None
    tree = ast.parse(Path(spec.origin).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module.split(".")[0])
    return imported


def test_modules_and_core_exports() -> None:
    """Verify the 36 docker modules, 3 embedded modules, entry point, and core runtime exports."""
    assert docker_pkg.__file__ is not None
    assert {p.stem for p in Path(docker_pkg.__file__).parent.glob("*.py") if p.stem != "__init__"} == set(
        EXPECTED_DOCKER_MODULES
    )
    assert embedded_pkg.__file__ is not None
    assert {p.stem for p in Path(embedded_pkg.__file__).parent.glob("*.py") if not p.stem.startswith("_")} == set(
        EXPECTED_EMBEDDED_MODULES
    )
    pytest11_eps = [ep for ep in entry_points(group="pytest11") if ep.name == "pytest_databases"]
    assert len(pytest11_eps) == 1 and pytest11_eps[0].value == "pytest_databases._service"
    assert hasattr(core_service, "docker_client")
    assert hasattr(core_service, "docker_service")
    assert hasattr(core_service, "pytest_sessionfinish")
    assert hasattr(core_service, "postgres_any_service")
    assert not hasattr(postgres, "postgres_any_service")
    assert not hasattr(embedded_postgres, "postgres_any_service")
    assert issubclass(ServiceReadinessTimeoutError, (TimeoutError, ValueError))
    assert top_level.CONTAINER_HOST_OVERRIDE_ENV == "PYTEST_DATABASES_HOST"
    assert callable(top_level.register_plugins)
    assert callable(top_level.resolve_postgres_backend)
    assert callable(top_level.should_skip_unavailable_runtime)
    assert callable(top_level.send_http_request)
    assert callable(top_level.create_s3_bucket)
    assert callable(top_level.remove_owned_networks)
    assert callable(top_level.has_active_owner_sessions)
    assert callable(core_types.get_container_internal_ip)
    assert callable(ContainerService.standalone)
    assert callable(ContainerService.ensure_network)
    assert hasattr(ContainerService, "temp_dir")
    assert hasattr(ServiceContainer, "container_port")
    assert {"host_port", "user", "tmpfs", "extra_hosts", "network", "network_aliases"} <= set(
        inspect.signature(DockerService.run).parameters
    )


@pytest.mark.parametrize(
    "module_name",
    [
        *(f"pytest_databases.docker.{mod}" for mod in EXPECTED_DOCKER_MODULES),
        *(f"pytest_databases.embedded.{mod}" for mod in EXPECTED_EMBEDDED_MODULES),
    ],
)
def test_modules_are_clientless(module_name: str) -> None:
    """Verify all 39 plugin modules avoid top-level driver imports and load cleanly."""
    assert _ast_top_level_imports(module_name).isdisjoint(FORBIDDEN_CLIENT_IMPORTS)
    importlib.import_module(module_name)


def test_postgres_replication_and_embedded() -> None:
    """Verify Postgres family, image defaults, replication, tmpfs params, and embedded DB contracts."""
    assert set(get_args(XdistIsolationLevel)) == {"database", "server"}
    assert set(get_args(PostgresXdistIsolationLevel)) == {"database", "server", "template"}
    assert get_xdist_worker_count() >= 0
    assert (get_xdist_worker_id() is None) == (get_xdist_worker_num() is None)
    assert not hasattr(postgres, "run_postgres_service")

    assert callable(postgres.provide_postgres_service)
    assert callable(postgres.provide_postgres_logical_service)
    assert callable(postgres.provide_postgres_replication_service)
    assert callable(postgres.provide_external_postgres_service)
    assert "tmpfs" in inspect.signature(postgres.provide_postgres_service).parameters
    assert "tmpfs" in inspect.signature(mysql.provide_mysql_service).parameters
    assert "tmpfs" in inspect.signature(mariadb.provide_mariadb_service).parameters
    assert "tmpfs" in inspect.signature(rustfs.provide_rustfs_service).parameters
    assert {f.name for f in fields(postgres.PostgresService)} >= {
        "host",
        "port",
        "container",
        "database",
        "user",
        "password",
    }
    assert {f.name for f in fields(postgres.PostgresReplicationService)} >= {"primary", "replica", "network"}
    assert {f.name for f in fields(mysql.MySQLReplicationService)} >= {"primary", "replica", "network"}
    assert hasattr(postgres, "postgres_command")
    assert hasattr(postgres, "postgres_logical_port")
    assert hasattr(postgres, "postgres_logical_service")
    assert hasattr(postgres, "postgres_19_service")
    assert hasattr(postgres, "pgvector_19_service")
    assert hasattr(postgres, "paradedb_19_service")
    assert hasattr(postgres, "postgres_replication_service")
    assert hasattr(postgres, "alloydb_omni_18_service")
    assert hasattr(postgres, "alloydb_omni_18_connection")
    assert hasattr(postgres, "alloydb_omni_18_port")
    assert hasattr(postgres, "postgres_gucs")
    assert hasattr(postgres, "postgres_init_sql")
    assert hasattr(postgres, "xdist_postgres_isolation_level")
    assert hasattr(postgres, "xdist_pgvector_isolation_level")
    assert hasattr(postgres, "xdist_paradedb_isolation_level")
    assert hasattr(postgres, "xdist_alloydb_omni_isolation_level")
    assert hasattr(postgres, "xdist_postgres_logical_isolation_level")
    assert hasattr(mysql, "mysql_2610_service")
    assert hasattr(mysql, "mysql_replication_service")
    assert hasattr(mariadb, "mariadb_131_service")
    assert inspect.unwrap(postgres.postgres_image)() == "postgres:19"
    assert inspect.unwrap(postgres.pgvector_image)() == "pgvector/pgvector:pg19"
    assert inspect.unwrap(postgres.paradedb_image)() == "paradedb/paradedb:latest-pg19"
    assert inspect.unwrap(postgres.alloydb_omni_image)() == "gcr.io/alloydb-omni/alloydbomni:18"
    assert inspect.unwrap(mysql.mysql_image)() == "mysql:8.4"
    assert inspect.unwrap(mariadb.mariadb_image)() == "mariadb:11.4"

    assert {f.name for f in fields(embedded_postgres.EmbeddedPostgresService)} >= {
        "host",
        "port",
        "user",
        "database",
        "data_dir",
        "process",
        "password",
    }
    assert hasattr(embedded_postgres, "embedded_postgres_conf")
    assert hasattr(embedded_postgres, "embedded_postgres_init_sql")
    assert hasattr(embedded_postgres, "embedded_postgres_initdb_args")
    assert hasattr(embedded_postgres, "embedded_postgres_locale")
    assert hasattr(embedded_postgres, "embedded_postgres_startup_timeout")
    assert {f.name for f in fields(embedded_sqlite.SqliteService)} == {"db_path"}
    assert hasattr(embedded_sqlite.SqliteService, "dsn")
    assert callable(embedded_sqlite.provide_sqlite_service)
    assert hasattr(embedded_sqlite, "sqlite_service")
    assert hasattr(embedded_sqlite, "sqlite_function_service")
    assert {f.name for f in fields(embedded_duckdb.DuckDBService)} == {"db_path"}
    assert hasattr(embedded_duckdb.DuckDBService, "dsn")
    assert callable(embedded_duckdb.provide_duckdb_service)
    assert hasattr(embedded_duckdb, "duckdb_service")
    assert hasattr(embedded_duckdb, "duckdb_function_service")


@pytest.mark.parametrize(
    ("fixture_fn", "expected_default"),
    [
        (bigquery.xdist_bigquery_isolation_level, "server"),
        (elastic_search.xdist_elasticsearch_isolation_level, "server"),
        (maildotnull.xdist_maildotnull_isolation_level, "server"),
        (mailpit.xdist_mailpit_isolation_level, "server"),
        (sqlanywhere.xdist_sqlanywhere_isolation_level, "server"),
        (teradata.xdist_teradata_isolation_level, "server"),
        (embedded_postgres.xdist_embedded_postgres_isolation_level, "template"),
    ],
)
def test_non_database_xdist_defaults(fixture_fn: Any, expected_default: str) -> None:
    """Verify providers whose default xdist isolation level differs from 'database'."""
    assert inspect.unwrap(fixture_fn)() == expected_default


@pytest.mark.parametrize(
    "service_cls",
    [
        azure_blob.AzureBlobService,
        floci.FlociAWSService,
        floci.FlociAzureService,
        floci.FlociGCPService,
        garage.GarageService,
        minio.MinioService,
        rustfs.RustfsService,
        seaweedfs.SeaweedFSService,
    ],
)
def test_object_storage_kwargs_properties(service_cls: type[ServiceContainer]) -> None:
    """Verify object storage services expose fsspec_kwargs and obstore_kwargs."""
    cls_any: Any = service_cls
    assert isinstance(cls_any.fsspec_kwargs, property)
    assert isinstance(cls_any.obstore_kwargs, property)


@pytest.mark.parametrize(
    "s3_cls",
    [minio.MinioService, rustfs.RustfsService, seaweedfs.SeaweedFSService, garage.GarageService],
)
def test_s3_service_support_subclasses(s3_cls: type[Any]) -> None:
    """Verify S3-compatible services inherit from ServiceContainer and S3ServiceSupport."""
    assert issubclass(s3_cls, (ServiceContainer, S3ServiceSupport))


@pytest.mark.parametrize(
    "service_cls",
    [
        postgres.PostgresService,
        cockroachdb.CockroachDBService,
        mysql.MySQLService,
        mariadb.MariaDBService,
        dolt.DoltService,
        mssql.MSSQLService,
        oracle.OracleService,
        yugabyte.YugabyteService,
        mongodb.MongoDBService,
        minio.MinioService,
        rustfs.RustfsService,
        redis.RedisService,
        valkey.ValkeyService,
        elastic_search.ElasticsearchService,
        bigquery.BigQueryService,
        spanner.SpannerService,
        gizmosql.GizmoSQLService,
        azure_blob.AzureBlobService,
        mailpit.MailpitService,
        maildotnull.MailDotNullService,
        pgbouncer.PgBouncerService,
    ],
)
def test_service_container_subclasses(service_cls: type[Any]) -> None:
    """Verify Docker service classes subclass ServiceContainer."""
    assert issubclass(service_cls, ServiceContainer)


def test_mailpit_pgbouncer_and_maildotnull() -> None:
    """Verify Mailpit, PgBouncer, and MailDotNull service fields, images, fixtures, and helpers."""
    assert {f.name for f in fields(mailpit.MailpitService)} >= {"host", "port", "container", "http_port"}
    assert inspect.unwrap(mailpit.mailpit_image)() == "axllent/mailpit:latest"
    assert hasattr(mailpit, "mailpit_service")
    assert hasattr(mailpit, "mailpit_inbox")
    assert hasattr(mailpit, "mailpit_smtp_port")
    assert hasattr(mailpit, "mailpit_http_port")
    assert callable(mailpit.provide_mailpit_service)
    assert callable(mailpit.is_mailpit_ready)
    assert callable(mailpit.MailpitService.wait_for_messages)
    assert callable(mailpit.MailpitService.search_messages)
    assert callable(mailpit.MailpitService.clear)

    assert {f.name for f in fields(pgbouncer.PgBouncerService)} >= {
        "host",
        "port",
        "container",
        "pool_mode",
        "user",
        "password",
        "database",
        "upstream",
    }
    assert inspect.unwrap(pgbouncer.pgbouncer_image)() == "edoburu/pgbouncer:v1.26.1-p1"
    assert inspect.unwrap(pgbouncer.pgbouncer_pool_mode)() == "transaction"
    assert hasattr(pgbouncer, "pgbouncer_port")
    assert hasattr(pgbouncer, "pgbouncer_service")
    assert hasattr(pgbouncer, "pgbouncer_transaction_service")
    assert hasattr(pgbouncer, "pgbouncer_statement_service")
    assert callable(pgbouncer.provide_pgbouncer_service)
    assert callable(pgbouncer.is_pgbouncer_ready)

    assert inspect.unwrap(maildotnull.maildotnull_image)() == "maildotnull/maildotnull:0.1.18"
    assert maildotnull.MAILDOTNULL_PROVIDERS == ("resend", "sendgrid", "mailgun", "postmark", "brevo", "mailjet", "ses")
    assert hasattr(maildotnull, "maildotnull_service")
    assert hasattr(maildotnull, "maildotnull_inbox")
    assert callable(maildotnull.provide_maildotnull_service)
    assert callable(maildotnull.is_maildotnull_ready)


def test_storage_oracle_mssql_spanner_and_cloud_services() -> None:
    """Verify S3 images, Oracle ADB, MSSQL, Spanner, Floci, Azure Blob, BigQuery, Hardcharger, and Teradata."""
    assert inspect.unwrap(seaweedfs.seaweedfs_image)() == "chrislusf/seaweedfs:latest"
    assert inspect.unwrap(garage.garage_image)() == "dxflrs/garage:v2.6.0"
    assert hasattr(seaweedfs, "seaweedfs_service")
    assert hasattr(garage, "garage_service")

    assert hasattr(oracle, "oracle_service")
    assert hasattr(oracle, "oracle_18c_service")
    assert hasattr(oracle, "oracle_23ai_service")
    assert hasattr(oracle, "oracle_26ai_service")
    assert hasattr(oracle, "oracle_adb_service")
    assert hasattr(oracle, "oracle_processes")
    assert isinstance(oracle.OracleADBService.mtls_connection_config, property)
    assert "p12_only" in inspect.signature(oracle.OracleADBService.build_wallet_zip).parameters
    assert callable(oracle.OracleService.grant_aq_privileges)

    assert callable(mssql.MSSQLService.ensure_login)
    assert callable(mssql.ensure_mssql_login)
    assert hasattr(mssql, "mssql_image")
    assert (
        "suppress_multiplexed_session_logs"
        in inspect.signature(spanner.configure_spanner_emulator_client_guards).parameters
    )

    assert hasattr(floci, "floci_aws_service")
    assert hasattr(floci, "floci_gcp_service")
    assert hasattr(floci, "floci_az_service")
    assert hasattr(floci, "floci_oci_service")
    assert hasattr(floci, "floci_aws_default_bucket_name")
    assert hasattr(floci, "floci_gcp_default_bucket_name")
    assert hasattr(floci, "floci_oci_default_bucket_name")
    assert hasattr(floci.FlociAzureService, "connection_string")
    assert callable(floci.FlociAzureService.ensure_container)
    assert hasattr(azure_blob, "xdist_azure_blob_isolation_level")
    assert hasattr(azure_blob, "azure_blob_image")
    assert hasattr(hardcharger, "hardcharger_service")
    assert hasattr(teradata, "teradata_service")
    assert bigquery.DEFAULT_BIGQUERY_DATASET == "test_dataset"
