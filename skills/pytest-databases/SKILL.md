---
name: pytest-databases
description: "Use when working with pytest_databases, Docker/Podman or embedded Postgres/SQLite/DuckDB, PgBouncer, Mailpit/MailDotNull, Postgres/pgvector/ParadeDB/AlloyDB Omni/replication, MySQL/MariaDB/Dolt/Doltgres, Oracle/MSSQL/Db2/Sybase/SQL Anywhere/Teradata, CockroachDB/YugabyteDB, MongoDB, Redis/Valkey, Elasticsearch, BigQuery/Spanner/PubSub, GizmoSQL/Hardcharger/Snowflake, MinIO/RustFS/SeaweedFS/Garage/Azurite, Redpanda/RabbitMQ, LocalStack, Floci, or Cloudflare. Not for mocked DBs."
---

# pytest-databases

`pytest-databases` (`>=0.22.0`) provides clientless container and embedded database, broker, SMTP/email-provider, S3 object-storage, and cloud-emulator fixtures across 39 plugin modules (36 `pytest_databases.docker.*` modules + 3 `pytest_databases.embedded.*` modules: `postgres`, `sqlite`, `duckdb`). Load only the modules a test suite uses and connect with the project's own driver via `*_service` coordinates (`v0.19.0` `*_connection` / `*_client` fixtures remain as lazy-import `DeprecationWarning` shims).

## Code Style Rules

- Prefer `*_service` fixtures and build the project's native driver (`asyncpg`, `psycopg`, `sqlspec`, `sqlalchemy`) from service coordinates (`host`, `port`, `user`, `password`, `database`, `.uri`, `.dsn`, `.connection_config`).
- Type fixtures with the service class exported from the same module (`PostgresService`, `PostgresReplicationService`, `PgBouncerService`, `RedisService`, `MinioService`, `SeaweedFSService`, `GarageService`, `FlociGCPService`, `MailpitService`, `MailDotNullService`, `SqliteService`, `DuckDBService`).
- Declare `pytest_plugins` in root `conftest.py`, or call `register_plugins(config, ...)` in a subdirectory `tests/integration/conftest.py`; load only needed backends, and never pull `*_service` into unconditional `autouse=True` fixtures so unit-only runs stay Docker-free.
- Name custom wrapper fixtures distinctly (for example `custom_alloydb_omni_service`) when declaring `pytest_plugins = ("pytest_databases.docker.postgres",)` in the same module so child plugin loading never shadows the wrapper.

## Quick Reference

### Install and Enable

```bash
uv add --group test "pytest-databases>=0.22.0"
```

```python
pytest_plugins = ["pytest_databases.docker.postgres"]
```

For subdirectory `tests/integration/conftest.py`, register plugins lazily instead of loading them globally:

```python
import pytest
from pytest_databases import register_plugins


def pytest_configure(config: pytest.Config) -> None:
    register_plugins(config, "postgres", "redis", "embedded.postgres")
```

Core entry point fixtures, helpers, and CLI flags:

- `container_runtime` (`ContainerRuntimeConfig`), `container_client` / `docker_client` (`DockerClient`), `container_service` / `docker_service` (`ContainerService` / `DockerService`, with `.temp_dir`, `.ensure_network(...)`, `.run(..., network=..., network_aliases=...)`, and `ContainerService.standalone()`)
- `register_plugins`, `resolve_postgres_backend`, `should_skip_unavailable_runtime`, `send_http_request`, `create_s3_bucket`, `remove_owned_networks`, `has_active_owner_sessions`, `ServiceReadinessTimeoutError`, `ServiceContainer.{container_port,copy_to,copy_from,exec_command,internal_ip}`, `pytest_databases.helpers.S3ServiceSupport`
- `--container-runtime={auto,docker,podman}`, `--keep-containers`, `--skip-unavailable-runtime`, `--postgres-backend={docker,embedded}`, `--session-id=<id>` (`PYTEST_DATABASES_HOST` overrides host resolution)

### Fixture Selection

| Need | Use |
| --- | --- |
| Service coordinates for your own driver | `postgres_service`, `alloydb_omni_service`, `redis_service`, `oracle_26ai_service`, `floci_gcp_service`, `mailpit_inbox`, `maildotnull_inbox`, `seaweedfs_service`, `garage_service`, etc. |
| Specific PostgreSQL-family version | `postgres_11_service`–`postgres_19_service`, `pgvector_13_service`–`pgvector_19_service`, `paradedb_15_service`–`paradedb_19_service`, `alloydb_omni_15_service`–`alloydb_omni_18_service` |
| Primary + streaming replica / CDC | `postgres_replication_service` (`PostgresReplicationService`), `mysql_replication_service` (`MySQLReplicationService`), `postgres_logical_service` (`wal_level=logical`) |
| Connection pooler fronting Postgres | `pytest_databases.docker.pgbouncer` (`pgbouncer_service`, `pgbouncer_transaction_service`, `pgbouncer_statement_service`) |
| Switchable Docker vs embedded Postgres | `postgres_any_service` (registered once in core `_service.py`; `--postgres-backend`, `postgres_backend` ini, or `PYTEST_DATABASES_POSTGRES_BACKEND`) |
| Host-process DBs (no container) | `embedded.postgres` (`embedded_postgres_service`), `embedded.sqlite` (`sqlite_service`, `sqlite_function_service`), `embedded.duckdb` (`duckdb_service`, `duckdb_function_service`) |
| SMTP & email-provider capture | `pytest_databases.docker.mailpit` (`mailpit_service`, `mailpit_inbox`) and `pytest_databases.docker.maildotnull` (`maildotnull_service`, `maildotnull_inbox` with SMTP + 7 provider HTTP APIs) |
| S3 object storage | `docker.minio`, `docker.rustfs`, `docker.seaweedfs` (`seaweedfs_service`), `docker.garage` (`garage_service`) — all inherit `S3ServiceSupport` |
| Custom Postgres / AlloyDB Omni options | `provide_postgres_service(...)` or override `postgres_gucs` / `postgres_init_sql` / `postgres_command` / `alloydb_omni_command` (`build_alloydb_omni_command(extra_gucs=...)`) |
| Parallel xdist isolation | `xdist_*_isolation_level` (`"database"`, `"server"`, or PostgreSQL `"template"`) — see [xdist.md](references/xdist.md) |

See [reference.md](references/reference.md) for the complete 39-module matrix.

<workflow>

## Workflow

1. Add `"pytest-databases>=0.22.0"` to the `test` group.
2. Register only the required `pytest_databases.docker.<module>` or `pytest_databases.embedded.<module>` entries via `pytest_plugins` or `register_plugins(config, ...)`.
3. Inject the typed `*_service` fixture (or `mailpit_inbox` / `maildotnull_inbox` / `*_function_service` for per-test isolation) and pass its coordinates (`.uri`, `.dsn`, `.connection_config`, or host/port/user/password/database) into the app's config.
4. Override session-scoped config fixtures (`*_image`, `*_port`, `*_password`, `*_env`, `*_mem_limit`, `*_tmpfs`, `*_startup_timeout`, `postgres_gucs`, `postgres_init_sql`, `postgres_command`, `alloydb_omni_command`, `postgres_template_options`) in `conftest.py`; see [config.md](references/config.md).
5. Under `pytest-xdist`, use `"database"` (default for most Docker providers), `"template"` for fast migrated PostgreSQL clones, or `"server"` for per-worker containers (`bigquery`, `elastic_search`, `mailpit`, `maildotnull`, `sqlanywhere`, and `teradata` default to `"server"`).

</workflow>

<guardrails>

## Guardrails

- **Never start manual compose/dev containers (`make start-infra`) before pytest.** Reason: `pytest-databases` manages ephemeral containers, loopback `127.0.0.1` (`resolve_service_host` / `DOCKER_HOST`) binding, and orphan cleanup automatically.
- **Use `provide_postgres_service` instead of hand-rolling `docker_service.run` + `exec_psql`.** Reason: `provide_postgres_service` handles readiness probes, xdist worker DB creation, `shm_size`, `tmpfs`, `init_sql`, and template cloning cleanly.
- **AlloyDB Omni 18 defaults**: `alloydb_omni_service`, `alloydb_omni_17_service`, and `alloydb_omni_18_service` preload `pg_textsearch`, set `shm_size="512m"`, and run `ALLOYDB_OMNI_INIT_SQL`. AlloyDB Omni 15/16 use `alloydb_omni_legacy_command`.
- **Use exact module names**: AlloyDB Omni, pgvector, ParadeDB, logical replication, and `postgres_replication_service` live in `docker.postgres`; PgBouncer in `docker.pgbouncer`; Dragonfly/KeyDB in `docker.redis`; Oracle 26ai/18c/ADB-Free in `docker.oracle`; Azurite in `docker.azure_blob`; SeaweedFS in `docker.seaweedfs`; Garage in `docker.garage`; Elasticsearch 7/8/9 in `docker.elastic_search`; Floci AWS/GCP/Azure/OCI in `docker.floci`; Mailpit in `docker.mailpit`; MailDotNull in `docker.maildotnull`; local Postgres/SQLite/DuckDB in `embedded.{postgres,sqlite,duckdb}`.
- **Never pre-create an empty DuckDB file.** Reason: `embedded.duckdb` yields a path inside a private temp directory; DuckDB rejects existing empty files and creates the file on first connect.
- **Use `PYTEST_DATABASES_NAMESPACE` for multi-worktree isolation.** Reason: `ContainerService` labels containers by `rootpath` digest plus `PYTEST_DATABASES_NAMESPACE` and uses advisory OS `FileLock` leases to avoid cross-session collisions.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] Installed version is `pytest-databases>=0.22.0` (clientless 39-module layout)
- [ ] `pytest_plugins` or `register_plugins(...)` registers only required modules from [reference.md](references/reference.md)
- [ ] Service fixtures are typed with their matching `*Service` class and never forced via `autouse=True`
- [ ] Custom Postgres/AlloyDB fixtures use `provide_postgres_service(...)` with a distinct fixture name
- [ ] Xdist and config overrides match [xdist.md](references/xdist.md) and [config.md](references/config.md)

</validation>

<example>

## Example: Customizing AlloyDB Omni 18 with `provide_postgres_service`

```python
from collections.abc import Generator

import pytest
from pytest_databases import DockerService
from pytest_databases.docker.postgres import (
    ALLOYDB_OMNI_INIT_SQL,
    PostgresService,
    PostgresXdistIsolationLevel,
    build_alloydb_omni_command,
    provide_postgres_service,
)

pytest_plugins = ("pytest_databases.docker.postgres",)

CUSTOM_ALLOYDB_COMMAND = build_alloydb_omni_command(
    extra_gucs={
        "google_columnar_engine.enable_auto_columnarization": "off",
        "max_connections": "500",
    }
)


@pytest.fixture(scope="session")
def custom_alloydb_omni_service(
    docker_service: DockerService,
    alloydb_omni_image: str,
    postgres_host: str,
    postgres_user: str,
    postgres_password: str,
    alloydb_omni_port: int | None,
    xdist_postgres_isolate: PostgresXdistIsolationLevel,
) -> Generator[PostgresService, None, None]:
    yield from provide_postgres_service(
        docker_service=docker_service,
        image=alloydb_omni_image,
        name="alloydb-omni-custom",
        host=postgres_host,
        user=postgres_user,
        password=postgres_password,
        xdist_postgres_isolate=xdist_postgres_isolate,
        host_port=alloydb_omni_port,
        timeout=90,
        command=CUSTOM_ALLOYDB_COMMAND,
        shm_size="512m",
        init_sql=ALLOYDB_OMNI_INIT_SQL,
    )
```

</example>

---

## References Index

- [Supported database patterns](references/databases.md) — service-first, PostgreSQL 19 & replication, AlloyDB Omni 18, PgBouncer, Mailpit/MailDotNull, SeaweedFS/Garage, embedded Postgres/SQLite/DuckDB, and cloud/broker emulator examples.
- [Complete fixture matrix](references/reference.md) — exact `v0.22.0` 39-module matrix, service classes, fixtures, and helper methods.
- [Xdist parallel testing](references/xdist.md) — `"database"`, `"server"`, and PostgreSQL `"template"` isolation levels.
- [Configuration](references/config.md) — CLI flags, environment variables, runtime resolution, and fixture overrides.
- [Troubleshooting](references/troubleshooting.md) — runtime, plugin load order, 4Kn storage, DuckDB lock/empty-file, and port failures.
- [Litestar testing](../litestar-testing/SKILL.md) — integrate container-backed services with Litestar test clients.

## Official References

- <https://pypi.org/project/pytest-databases/0.22.0/>
- <https://litestar-org.github.io/pytest-databases/latest/>
- <https://github.com/litestar-org/pytest-databases>
- <https://github.com/litestar-org/pytest-databases/tree/main/src/pytest_databases/docker>
- <https://github.com/litestar-org/pytest-databases/tree/main/src/pytest_databases/embedded>

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Testing](../litestar-styleguide/references/testing.md)
- [Python](../litestar-styleguide/references/python.md)
