# Supported Database Patterns

- [PostgreSQL and AlloyDB Omni 18](#postgresql-and-alloydb-omni-18)
- [PgBouncer Pooling](#pgbouncer-pooling)
- [Embedded PostgreSQL, SQLite, and DuckDB](#embedded-postgresql-sqlite-and-duckdb)
- [Mailpit and MailDotNull](#mailpit-and-maildotnull)
- [S3-Compatible Object Storage](#s3-compatible-object-storage)
- [Cloud, Analytics, and Broker Emulators](#cloud-analytics-and-broker-emulators)

Every provider is clientless at startup and readiness time. Consume `*_service` and construct your own client from its coordinates.

## PostgreSQL and AlloyDB Omni 18

```python
import asyncpg
from pytest_databases.docker.postgres import PostgresService

pytest_plugins = ["pytest_databases.docker.postgres"]


async def test_alloydb_omni_18(alloydb_omni_service: PostgresService) -> None:
    conn = await asyncpg.connect(
        host=alloydb_omni_service.host,
        port=alloydb_omni_service.port,
        user=alloydb_omni_service.user,
        password=alloydb_omni_service.password,
        database=alloydb_omni_service.database,
    )
    try:
        assert await conn.fetchval("SELECT 1") == 1
    finally:
        await conn.close()
```

`pytest_databases.docker.postgres` provides PostgreSQL `11-19` (default `postgres:19`), streaming replication (`postgres_replication_service` with `.primary`, `.replica`, and a managed network), logical replication (`postgres_logical_service`, `wal_level=logical`), pgvector `13-19` (`pgvector/pgvector:pg19`), ParadeDB `15-19` (`paradedb/paradedb:latest-pg19`), and AlloyDB Omni `15-18` (`gcr.io/alloydb-omni/alloydbomni:18`).

`alloydb_omni_service`, `alloydb_omni_17_service`, and `alloydb_omni_18_service` launch with `alloydb_omni_command` (`build_alloydb_omni_command(include_textsearch=True)`), `shm_size="512m"`, and `ALLOYDB_OMNI_INIT_SQL` (versions `15`/`16` use `alloydb_omni_legacy_command`, omitting `pg_textsearch`):

```python
import pytest
from pytest_databases.docker.postgres import build_alloydb_omni_command


@pytest.fixture(scope="session")
def alloydb_omni_command() -> list[str]:
    return build_alloydb_omni_command(extra_gucs={"google_columnar_engine.enabled": "off", "max_connections": "500"})
```

## PgBouncer Pooling

Enable both `pytest_databases.docker.postgres` and `pytest_databases.docker.pgbouncer` (`edoburu/pgbouncer:v1.26.1-p1`) and request `pgbouncer_service` (default `pgbouncer_pool_mode="transaction"`), `pgbouncer_transaction_service`, or `pgbouncer_statement_service`.

## Embedded PostgreSQL, SQLite, and DuckDB

No container daemon required:

- `embedded.postgres` uses `pgembed` (Python `>=3.12`), `pgserver` (`<3.12`), or `PG_BIN_DIR`.
- `embedded.sqlite` and `embedded.duckdb` yield worker-isolated paths under `tmp_path_factory.getbasetemp()` (`*_service` session-scoped, `*_function_service` per test). Never pre-create an empty DuckDB file; wrap `sqlite3.connect(sqlite_service.dsn)` in `contextlib.closing(...)`.

```python
import sqlite3
from contextlib import closing
from pytest_databases.embedded.sqlite import SqliteService

pytest_plugins = ["pytest_databases.embedded.sqlite"]


def test_sqlite_isolated(sqlite_function_service: SqliteService) -> None:
    with closing(sqlite3.connect(sqlite_function_service.dsn)) as conn:
        conn.execute("CREATE TABLE users (name TEXT NOT NULL)")
        assert conn.execute("SELECT count(*) FROM users").fetchone() == (0,)
```

## Mailpit and MailDotNull

- `docker.mailpit` (`axllent/mailpit:latest`): dynamic SMTP (`1025`) and HTTP API (`8025`) ports. Use `mailpit_inbox` (function-scoped, cleared before/after each test) or `mailpit_service` (session-scoped). Helpers: `info`, `list_messages`, `search_messages`, `get_message`, `get_message_headers`, `get_message_raw`, `delete_messages`, `clear`, `wait_for_messages`.
- `docker.maildotnull` (`maildotnull/maildotnull:0.1.18`): SMTP, STARTTLS, SMTPS, plus 7 HTTP provider APIs (`resend`, `sendgrid`, `mailgun`, `postmark`, `brevo`, `mailjet`, `ses`).

```python
from pytest_databases.docker.maildotnull import MailDotNullService

pytest_plugins = ["pytest_databases.docker.maildotnull"]


def test_resend_api_capture(maildotnull_inbox: MailDotNullService) -> None:
    maildotnull_inbox.send_provider_email(
        "resend",
        {"from": "noreply@example.com", "to": ["user@example.com"], "subject": "Hello", "text": "Hi"},
    )
    assert len(maildotnull_inbox.list_messages()) == 1
```

## S3-Compatible Object Storage

`MinioService` (`cgr.dev/chainguard/minio:latest`), `RustfsService` (`rustfs/rustfs:latest`), `SeaweedFSService` (`chrislusf/seaweedfs:latest`), and `GarageService` (`dxflrs/garage:v2.6.0`) inherit `S3ServiceSupport`, pre-create default buckets via stdlib SigV4 HTTP, and expose `.endpoint_url`, `.fsspec_kwargs`, `.obstore_kwargs`, and `.ensure_bucket(name)`. (`AzureBlobService`, `FlociAWSService`, `FlociGCPService`, and `FlociAzureService` also expose `.fsspec_kwargs` and `.obstore_kwargs`.)

## Cloud, Analytics, and Broker Emulators

- **Oracle ADB-Free (`oracle_adb_service`)**: extracts mTLS wallets to `oracle_adb_wallet_dir`, exposes `.mtls_connection_config` and `build_wallet_zip(..., p12_only=False)`, and sets `oracle_adb_filesystemio_options="NONE"` for 4Kn/overlayfs hosts. `OracleService` adds `grant_aq_privileges()`, `.easy_connect`, `.connection_config`, `.url()`, and `oracle_processes`.
- **SQL Server (`mssql_service`)**: default 2022, `.connection_config`, `.url()`, `ensure_login()`.
- **IBM Db2 (`db2_service`)**: sets `db2_4k_device_support=True` by default.
- **Sybase ASE (`sybase_service`) / SQL Anywhere (`sqlanywhere_service`)**: clientless TDS/SQL Anywhere (`sqlanywhere` defaults to `"server"` xdist isolation).
- **Teradata Vantage (`teradata_service`, `teradata_external_service`)**: BYO image (`TERADATA_IMAGE`) or external endpoint (`TERADATA_EXTERNAL_HOST`); `"server"` default isolation.
- **Doltgres / Hardcharger / Snowflake**: `dolthub/doltgresql:latest`, `ghcr.io/gizmodata/hardcharger:latest`, and `embucket/embucket:0.2.2` (with wire-compat proxy).
- **Floci (`floci_{aws,gcp,az,oci}_service`)**: GraalVM native multi-cloud gateway (`4566`); `FlociAzureService` exposes `.connection_string`, `.fsspec_kwargs`, `.obstore_kwargs`, and `ensure_container()`.
- **LocalStack / MiniStack (`localstack_service`)**: defaults to tokenless `ministackorg/ministack:latest`.
- **Cloudflare (`cloudflare_service`)**: Miniflare 5 KV, R2 (SigV4 S3), and D1.
- **Redpanda / RabbitMQ / Pub/Sub**: dynamic host port discovery.
