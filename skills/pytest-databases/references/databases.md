# Supported Database Patterns

Every provider in `pytest-databases` (`>=0.22.0`) is clientless at startup and readiness check time. Consume the `*_service` fixture and construct the project's own database, cache, storage, SMTP, or message broker client from its coordinates.

## Service-first pattern: PostgreSQL & AlloyDB Omni 18

```python
import asyncpg
from pytest_databases.docker.postgres import PostgresService

pytest_plugins = ["pytest_databases.docker.postgres"]


async def test_alloydb_omni_18(
    alloydb_omni_service: PostgresService,
) -> None:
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

`pytest_databases.docker.postgres` provides:

- PostgreSQL 11–19 (`postgres_service`, `postgres_11_service`–`postgres_19_service`, default `postgres:19`, overridable via `POSTGRES_IMAGE` or `POSTGRES_VERSION`)
- Primary + streaming replica (`postgres_replication_service`, `provide_postgres_replication_service`, returning `PostgresReplicationService` with `.primary`, `.replica`, and a managed Docker network)
- Logical replication / CDC (`postgres_logical_service`, `provide_postgres_logical_service`, configured with `wal_level=logical`)
- pgvector 13–19 (`pgvector_service`, `pgvector_13_service`–`pgvector_19_service`, default `pgvector/pgvector:pg19`)
- ParadeDB 15–19 (`paradedb_service`, `paradedb_15_service`–`paradedb_19_service`, default `paradedb/paradedb:latest-pg19`)
- AlloyDB Omni 15–18 (`alloydb_omni_service`, `alloydb_omni_15_service`–`alloydb_omni_18_service`, default `gcr.io/alloydb-omni/alloydbomni:18`)
- Flavor-specific overrides (`postgres_gucs`, `postgres_init_sql`, `{pgvector,paradedb,alloydb_omni,postgres_logical}_{command,shm_size,template_*}`, and `xdist_{pgvector,paradedb,alloydb_omni,postgres_logical}_isolation_level`)

### Preloading `pg_textsearch` and customizing GUCs on AlloyDB Omni 18

`alloydb_omni_service`, `alloydb_omni_17_service`, and `alloydb_omni_18_service` automatically launch with `alloydb_omni_command` (`build_alloydb_omni_command(include_textsearch=True)`), `shm_size="512m"`, and `ALLOYDB_OMNI_INIT_SQL`, which preloads `pg_textsearch` and initializes `vector`, `alloydb_scann`, `google_ml_integration`, `alloydb_ai_nl`, and `pg_textsearch`. (`alloydb_omni_15_service` and `alloydb_omni_16_service` use `alloydb_omni_legacy_command`, which omits `pg_textsearch`.) To add or override postmaster GUCs, override `alloydb_omni_command` (or set `ALLOYDB_OMNI_COMMAND`):

```python
import pytest
from pytest_databases.docker.postgres import build_alloydb_omni_command


@pytest.fixture(scope="session")
def alloydb_omni_command() -> list[str]:
    return build_alloydb_omni_command(
        extra_gucs={
            "google_columnar_engine.enabled": "off",
            "max_connections": "500",
        }
    )
```

## PgBouncer connection pooling

`pytest_databases.docker.pgbouncer` fronts `postgres_service` with `edoburu/pgbouncer:v1.26.1-p1` verified by a stdlib PostgreSQL `SSLRequest` probe. Enable both `pytest_databases.docker.postgres` and `pytest_databases.docker.pgbouncer`, then request `pgbouncer_service` (`pgbouncer_pool_mode`, default `"transaction"`), `pgbouncer_transaction_service`, or `pgbouncer_statement_service`.

## Embedded PostgreSQL, SQLite, and DuckDB (no container daemon required)

`pytest_databases.embedded.postgres` runs a local PostgreSQL cluster using `pgembed` (Python `>=3.12`), `pgserver` (`<3.12`), or a host `PG_BIN_DIR` over a stdlib wire-protocol client:

```python
from pytest_databases.embedded.postgres import EmbeddedPostgresService

pytest_plugins = ["pytest_databases.embedded.postgres"]


def test_embedded_postgres(
    embedded_postgres_service: EmbeddedPostgresService,
) -> None:
    assert embedded_postgres_service.port > 0
    assert embedded_postgres_service.database
```

`pytest_databases.embedded.sqlite` and `pytest_databases.embedded.duckdb` provide worker-isolated database file paths under `tmp_path_factory.getbasetemp()` without Docker or Podman:

- `sqlite_service` / `duckdb_service`: session-scoped, one file per xdist worker (`pytest_databases_<worker>.db` / `.duckdb`).
- `sqlite_function_service` / `duckdb_function_service`: function-scoped, fresh path per test.
- Standalone context managers: `provide_sqlite_service(directory=None, *, name="pytest_databases", cleanup_mode="delete")` and `provide_duckdb_service(...)`.
- Let the first connection create the file (DuckDB rejects existing empty files). Wrap `sqlite3.connect(sqlite_service.dsn)` in `contextlib.closing(...)` so handles close before teardown.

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

## Mailpit and MailDotNull email testing

`pytest_databases.docker.mailpit` starts `axllent/mailpit:latest` with dynamic SMTP (`1025`) and HTTP API (`8025`) ports and stdlib REST helpers (`info`, `list_messages`, `search_messages`, `get_message`, `get_message_headers`, `get_message_raw`, `delete_messages`, `clear`, `wait_for_messages`):

```python
import smtplib
from email.message import EmailMessage

from pytest_databases.docker.mailpit import MailpitService

pytest_plugins = ["pytest_databases.docker.mailpit"]


def test_send_email(mailpit_inbox: MailpitService) -> None:
    message = EmailMessage()
    message["Subject"] = "Welcome"
    message["From"] = "noreply@example.com"
    message["To"] = "user@example.com"
    message.set_content("Hello from Mailpit.")

    with smtplib.SMTP(mailpit_inbox.host, mailpit_inbox.port) as smtp:
        smtp.send_message(message)

    messages = mailpit_inbox.list_messages()
    assert len(messages) == 1
    assert mailpit_inbox.get_message(messages[0]["ID"])["Subject"] == "Welcome"
```

Use `mailpit_inbox` (function-scoped, cleared before and after each test) for isolated tests or `mailpit_service` (session-scoped) for shared state. `mailpit_inbox.connection_config` returns `{"host", "port", "use_tls": False}`.

For HTTP email-provider APIs (`resend`, `sendgrid`, `mailgun`, `postmark`, `brevo`, `mailjet`, `ses`) alongside SMTP, STARTTLS, and SMTPS, use `pytest_databases.docker.maildotnull` (`maildotnull_service` / `maildotnull_inbox`, `maildotnull/maildotnull:0.1.18`):

```python
from pytest_databases.docker.maildotnull import MailDotNullService

pytest_plugins = ["pytest_databases.docker.maildotnull"]


def test_resend_api_capture(maildotnull_inbox: MailDotNullService) -> None:
    maildotnull_inbox.send_provider_email(
        "resend",
        {"from": "noreply@example.com", "to": ["user@example.com"], "subject": "Hello", "text": "Hi"},
    )
    messages = maildotnull_inbox.list_messages()
    assert len(messages) == 1
```

## S3-compatible object storage: MinIO, RustFS, SeaweedFS, & Garage

`MinioService` (`cgr.dev/chainguard/minio:latest`), `RustfsService` (`rustfs/rustfs:latest`), `SeaweedFSService` (`chrislusf/seaweedfs:latest`), and `GarageService` (`dxflrs/garage:v2.6.0`) all inherit `pytest_databases.helpers.S3ServiceSupport`, pre-create their default bucket via stdlib AWS SigV4 HTTP calls without sidecar containers, and expose `.endpoint_url`, `.fsspec_kwargs`, `.obstore_kwargs`, and `.ensure_bucket(name)`. (`AzureBlobService`, `FlociAWSService`, `FlociGCPService`, and `FlociAzureService` also expose `.fsspec_kwargs` and `.obstore_kwargs`.)

## Cloud, analytics, & broker emulators

- **Oracle Autonomous Database Free (`oracle_adb_service`)**: Extracts mTLS wallets to `oracle_adb_wallet_dir`, exposes `.mtls_connection_config` and `build_wallet_zip(..., p12_only=False)`, and applies `oracle_adb_filesystemio_options="NONE"` by default so 4Kn/overlayfs hosts work out of the box. `OracleService` adds `grant_aq_privileges()`, `.easy_connect`, `.connection_config`, and `.url()`; `oracle_processes` raises `SPFILE` `processes` once per container.
- **SQL Server (`mssql_service`)**: Supports `MSSQL_IMAGE` / `MSSQL_VERSION` (default 2022), `.connection_config`, `.url()`, and `ensure_login()` (`ensure_mssql_login`).
- **IBM Db2 (`db2_service`)**: Applies `db2_4k_device_support=True` (`DB2_4K_DEVICE_SUPPORT=ON` / `DB2_DIRECT_IO=NO`) by default.
- **Sybase ASE (`sybase_service`) & SAP SQL Anywhere (`sqlanywhere_service`)**: Clientless TDS/SQL Anywhere containers (`sqlanywhere_service` defaults to `"server"` xdist isolation).
- **Teradata Vantage (`teradata_service`, `teradata_external_service`)**: BYO container (`TERADATA_IMAGE`) or external endpoint (`TERADATA_EXTERNAL_HOST`) with clientless TCP readiness, `.connection_config`, and `"server"` default xdist isolation.
- **Doltgres (`doltgres_service`)**: PostgreSQL-wire Dolt (`dolthub/doltgresql:latest`).
- **Hardcharger (`hardcharger_service`)**: DuckDB Chargewire HTTP/Arrow analytics server (`ghcr.io/gizmodata/hardcharger:latest`).
- **Snowflake (`snowflake_service`)**: Embucket Snowflake REST v1 emulator (`embucket/embucket:0.2.2`) with wire-compat proxy support for `describeOnly` requests and multi-row array `VALUES` bindings.
- **Floci (`floci_aws_service`, `floci_gcp_service`, `floci_az_service`, `floci_oci_service`)**: Lightweight GraalVM native multi-cloud emulators (`4566` gateway; GCP compat proxy optional) with worker-isolated `floci_{aws,gcp,oci}_default_bucket_name` and `floci_az_default_container_name` fixtures (`FlociAzureService` exposes `.connection_string`, `.fsspec_kwargs`, `.obstore_kwargs`, and `ensure_container()`).
- **LocalStack / MiniStack (`localstack_service`)**: Tokenless `ministackorg/ministack:latest` default (LocalStack opt-in via `LOCALSTACK_IMAGE` + optional `LOCALSTACK_AUTH_TOKEN`).
- **Cloudflare (`cloudflare_service`)**: Miniflare 5 local explorer + R2 S3 SigV4 endpoint for KV, R2, and D1.
- **Redpanda (`redpanda_service`), RabbitMQ (`rabbitmq_service`), Pub/Sub (`pubsub_service`)**: Clientless message broker fixtures with dynamic host port discovery.
