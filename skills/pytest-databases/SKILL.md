---
name: pytest-databases
description: "Provide clientless Docker, Podman, and embedded database, cache, email, S3, and cloud-emulator pytest fixtures. Use when integrating pytest_databases or xdist worker isolation. Don't use for mocked DB clients."
license: MIT
user-invocable: false
disable-slash-command: true
---

# pytest-databases

Clientless container and embedded fixtures across 39 plugin modules (36 `pytest_databases.docker.*` + 3 `pytest_databases.embedded.*`: `postgres`, `sqlite`, `duckdb`).

## Rules

- Prefer `*_service` fixtures and construct the project's own driver (`asyncpg`, `psycopg`, `sqlspec`, `sqlalchemy`) from service coordinates (`host`, `port`, `user`, `password`, `database`, `.uri`, `.dsn`, `.connection_config`). Legacy `*_connection` / `*_client` fixtures are deprecated lazy-import shims.
- Type fixtures with the matching `*Service` class exported from the same module (`PostgresService`, `PostgresReplicationService`, `PgBouncerService`, `RedisService`, `MinioService`, `SeaweedFSService`, `GarageService`, `FlociGCPService`, `MailpitService`, `MailDotNullService`, `SqliteService`, `DuckDBService`).
- Register only required modules via `pytest_plugins` in root `conftest.py` or `register_plugins(config, ...)` in a subdirectory `tests/integration/conftest.py`. Never pull `*_service` into unconditional `autouse=True` fixtures so unit runs stay Docker-free.
- Never start manual Compose/dev containers before pytest; `pytest-databases` manages ephemeral containers, loopback binding (`PYTEST_DATABASES_HOST`), advisory `FileLock` leases, and orphan cleanup (`PYTEST_DATABASES_NAMESPACE` isolates worktrees).
- Use `provide_postgres_service(...)` instead of hand-rolling `docker_service.run` + `exec_psql`, and give custom wrapper fixtures distinct names (e.g. `custom_alloydb_omni_service`) when declaring `pytest_plugins = ("pytest_databases.docker.postgres",)` in the same module so child plugin loading does not shadow them.
- `alloydb_omni_service`, `alloydb_omni_17_service`, and `alloydb_omni_18_service` preload `pg_textsearch`, set `shm_size="512m"`, and run `ALLOYDB_OMNI_INIT_SQL` (`15`/`16` use `alloydb_omni_legacy_command`).
- Use exact module paths: AlloyDB Omni, pgvector, ParadeDB, logical replication, and `postgres_replication_service` live in `docker.postgres`; PgBouncer in `docker.pgbouncer`; Dragonfly/KeyDB in `docker.redis`; Oracle 26ai/18c/ADB-Free in `docker.oracle`; Azurite in `docker.azure_blob`; SeaweedFS in `docker.seaweedfs`; Garage in `docker.garage`; Elasticsearch 7/8/9 in `docker.elastic_search`; Floci in `docker.floci`; Mailpit in `docker.mailpit`; MailDotNull in `docker.maildotnull`; local Postgres/SQLite/DuckDB in `embedded.{postgres,sqlite,duckdb}`.
- Never pre-create an empty DuckDB file (`db_path.touch()`); `embedded.duckdb` yields a path inside a private temp directory and DuckDB rejects zero-byte files.
- Under `pytest-xdist`, most Docker providers default to `"database"`, `embedded.postgres` defaults to `"template"`, and `bigquery`, `elastic_search`, `mailpit`, `maildotnull`, `sqlanywhere`, and `teradata` default to `"server"`.
- Pair with the `litestar` skill for `TestClient` / `AsyncTestClient` integration.

## Minimal Custom AlloyDB Omni 18 Example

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

## References

| File | Read when |
| --- | --- |
| [references/databases.md](references/databases.md) | Wiring Postgres/AlloyDB/PgBouncer, embedded DBs, Mailpit/MailDotNull, S3 storage, or cloud/broker emulators |
| [references/reference.md](references/reference.md) | Looking up relational/embedded plugin modules, fixtures, or core `pytest_databases` runtime exports |
| [references/reference-services.md](references/reference-services.md) | Looking up cache, search, storage, broker, email, cloud-emulator modules, or key service methods |
| [references/xdist.md](references/xdist.md) | Configuring `"database"`, `"server"`, or PostgreSQL `"template"` isolation under `pytest-xdist` |
| [references/config.md](references/config.md) | Setting CLI flags (`--container-runtime`, `--keep-containers`, `--postgres-backend`), env vars, or override fixtures |
| [references/troubleshooting.md](references/troubleshooting.md) | Fixing plugin shadowing, `pg_textsearch`, runtime discovery, 4Kn Direct I/O, or DuckDB empty-file errors |
