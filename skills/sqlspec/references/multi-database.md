# Multi-Database Configuration

- [Registry & Per-Key Model](#registry--per-key-model)
- [Async + Sync Mixing & Pooling](#async--sync-mixing--pooling)
- [Pool-Per-Role & Hybrid OLTP/OLAP](#pool-per-role--hybrid-oltpolap)
- [Lazy `config.py` with `sqlspec.utils.env`](#lazy-configpy-with-sqlspecutilsenv)
- [Pitfalls](#pitfalls)

## Registry & Per-Key Model

`SQLSpec` stores configs keyed by `id(config)` — hold the returned reference from `add_config(config)`. Framework extensions read `connection_key` (default `"db_connection"`), `session_key` (`"db_session"`), and `pool_key` (`"db_pool"`) from `extension_config["<framework>"]`.

```python
from sqlspec import SQLSpec
from sqlspec.adapters.asyncpg import AsyncpgConfig
from sqlspec.adapters.duckdb import DuckDBConfig

sqlspec = SQLSpec()
primary = sqlspec.add_config(
    AsyncpgConfig(
        connection_config={"dsn": "postgresql://app:app@primary:5432/orders", "min_size": 5, "max_size": 20},
        extension_config={
            "starlette": {
                "commit_mode": "autocommit",
                "connection_key": "primary_connection",
                "session_key": "primary_session",
                "pool_key": "primary_pool",
            }
        },
    )
)
analytics = sqlspec.add_config(
    DuckDBConfig(
        connection_config={"database": "/var/lib/app/analytics.duckdb"},
        extension_config={
            "starlette": {
                "commit_mode": "manual",
                "connection_key": "analytics_connection",
                "session_key": "analytics_session",
                "pool_key": "analytics_pool",
            }
        },
    )
)
```

Runtime lookup: `plugin.get_session(request, key="primary_session")` and `plugin.get_connection(request, key="analytics_connection")`. `key=None` selects the first registered config.

## Async + Sync Mixing & Pooling

`add_config()` accepts both sync and async configs in one registry. Framework extensions await async configs and run sync configs in a threadpool (or via `PortalProvider` in Flask). Each config owns an independent pool — registering the same DSN twice creates two pools. Size pools independently in each adapter's `connection_config`.

Migrations iterate `sqlspec.configs.values()` and track history independently per bind (own `script_location` and `version_table_name`).

## Pool-Per-Role & Hybrid OLTP/OLAP

Isolate workload roles (`web`, `worker`, `channels`) even against one PostgreSQL database so slow jobs or `LISTEN/NOTIFY` listeners never starve HTTP traffic:

```python
from pathlib import Path
from sqlspec import StatementConfig, uuid7
from sqlspec.adapters.adbc import AdbcConfig
from sqlspec.adapters.asyncpg import AsyncpgConfig, AsyncpgPoolConfig
from sqlspec.adapters.duckdb import DuckDBConfig, DuckDBPoolParams

web_db = AsyncpgConfig(
    connection_config=AsyncpgPoolConfig(
        dsn="postgresql://app:app@localhost/app", min_size=2, max_size=10, command_timeout=60.0
    ),
    extension_config={"litestar": {"disable_di": True, "manage_lifespan": True}},
)
channels_db = AsyncpgConfig(
    connection_config=AsyncpgPoolConfig(
        dsn="postgresql://app:app@localhost/app", min_size=1, max_size=2, command_timeout=60.0
    ),
    extension_config={
        "events": {"backend": "notify", "listener_queue_capacity": 1024},
        "litestar": {
            "disable_di": True,
            "manage_lifespan": True,
            "connection_key": "channels_db_connection",
            "pool_key": "channels_db_pool",
            "session_key": "channels_db_session",
        },
    },
)
serving_duckdb = DuckDBConfig(
    connection_config=DuckDBPoolParams(
        database=f":memory:workspace-{uuid7().hex}",
        parquet_metadata_cache=True,
        enable_external_file_cache=False,
        pool_min_size=1,
        pool_max_size=4,
    ),
    driver_features={"enable_uuid_conversion": False},
    extension_config={
        "litestar": {
            "disable_di": True,
            "manage_lifespan": True,
            "connection_key": "workspace_db_connection",
            "pool_key": "workspace_db_pool",
            "session_key": "workspace_db_session",
        }
    },
)


def create_job_etl_config(working_dir: Path) -> AdbcConfig:
    return AdbcConfig(
        connection_config={"uri": f"duckdb://{working_dir / 'job.duckdb'}", "autocommit": True},
        statement_config=StatementConfig(dialect="duckdb"),
    )
```

## Lazy `config.py` with `sqlspec.utils.env`

```python
from dataclasses import dataclass, field
from functools import lru_cache
from sqlspec import SQLSpec
from sqlspec.adapters.asyncpg import AsyncpgConfig
from sqlspec.utils.env import get_env, get_env_with_aliases


@dataclass
class DatabaseSettings:
    URL: str = field(
        default_factory=get_env_with_aliases(
            "DATABASE_URL", "POSTGRES_URL", default="postgresql://app:app@localhost:5432/app"
        )
    )
    POOL_MAX_SIZE: int = field(default_factory=get_env("DATABASE_POOL_MAX_SIZE", default=10, type_hint=int))


@lru_cache(maxsize=1)
def get_db_manager() -> SQLSpec:
    return SQLSpec()


@lru_cache(maxsize=1)
def get_db_config() -> AsyncpgConfig:
    settings = DatabaseSettings()
    return get_db_manager().add_config(
        AsyncpgConfig(connection_config={"dsn": settings.URL, "max_size": settings.POOL_MAX_SIZE})
    )
```

Point `[tool.sqlspec]` in `pyproject.toml` at `config = "app.config:get_db_config"`.

## Pitfalls

- Duplicate keys overwrite `request.state` slots (or raise `ImproperConfigurationError` at `init_app`). Always set unique keys per bind.
- `SQLSpec` registry mutation is not thread-safe — call `add_config()` at startup only.
- No cross-bind transactions: use an outbox or saga for atomic multi-DB writes.
- Use `commit_mode="manual"` for read-only analytics binds (see [commit-modes.md](commit-modes.md)).
- `extension_config` blocks are framework-namespaced; `"starlette"` is ignored by Litestar and vice versa.
