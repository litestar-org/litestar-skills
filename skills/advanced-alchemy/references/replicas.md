# Read Replica Configuration

## Overview

Advanced Alchemy provides built-in read/write routing that automatically directs write operations (INSERT, UPDATE, DELETE) to a primary database and read operations (SELECT) to one or more read replicas. The routing is transparent to repository and service code.

In practice, you **configure routing once** and let repositories/services use it transparently. Reads automatically go to replicas, writes go to the primary — no code changes needed in your service layer.

For low-level routing control (context managers, explicit bind groups), see the AA routing reference: <https://advanced-alchemy.litestar.dev/latest/reference/config/routing.html>

---

## Configuration

### Basic: Primary + Read Replicas

Use `engines={...}` (the legacy `primary_connection_string` and `read_replicas` fields emit `DeprecationWarning` in `1.13.0` and are removed in `2.0.0`):

```python
from advanced_alchemy.config import SQLAlchemyAsyncConfig
from advanced_alchemy.config.routing import RoutingConfig

db_config = SQLAlchemyAsyncConfig(
    routing_config=RoutingConfig(
        engines={
            "default": ["postgresql+asyncpg://user:pass@primary:5432/app"],
            "read": [
                "postgresql+asyncpg://user:pass@replica1:5432/app",
                "postgresql+asyncpg://user:pass@replica2:5432/app",
            ],
        },
    ),
)
```

When `routing_config` is provided, do **not** also set `connection_string` -- they are mutually exclusive.

### Advanced: Named Engine Groups

For more complex topologies (analytics databases, reporting replicas, etc.), use the `engines` dict directly:

```python
from advanced_alchemy.config.routing import RoutingConfig, EngineConfig

routing = RoutingConfig(
    engines={
        "default": [
            EngineConfig(
                connection_string="postgresql+asyncpg://user:pass@primary:5432/app",
                name="primary",
            ),
        ],
        "read": [
            EngineConfig(
                connection_string="postgresql+asyncpg://user:pass@replica1:5432/app",
            ),
            EngineConfig(
                connection_string="postgresql+asyncpg://user:pass@replica2:5432/app",
            ),
        ],
        "analytics": [
            "postgresql+asyncpg://user:pass@warehouse:5432/analytics",
        ],
    },
    default_group="default",
    read_group="read",
)
```

The `default_group` is used for writes and fallback. The `read_group` is used for SELECT queries.

---

## RoutingConfig Reference

```python
from advanced_alchemy.config.routing import RoutingConfig, RoutingStrategy
```

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `primary_connection_string` | `str \| None` | `None` | Deprecated in `1.13.0` (removed in `2.0.0`); use `engines["default"]` |
| `read_replicas` | `list[str \| EngineConfig]` | `[]` | Deprecated in `1.13.0` (removed in `2.0.0`); use `engines["read"]` |
| `engines` | `dict[str, list[str \| EngineConfig]]` | `{}` | Named engine groups |
| `default_group` | `str` | `"default"` | Group used for write operations |
| `read_group` | `str` | `"read"` | Group used for read operations |
| `routing_strategy` | `RoutingStrategy` | `ROUND_ROBIN` | Engine selection strategy |
| `enabled` | `bool` | `True` | Enable/disable routing |
| `sticky_after_write` | `bool` | `True` | Route reads to primary after first write |
| `reset_stickiness_on_commit` | `bool` | `True` | Reset stickiness after commit |

### EngineConfig

`EngineConfig` defines database connection URLs, weights, and labels. `ReplicaConfig` is also available as a backward-compatible alias.

```python
from advanced_alchemy.config.routing import EngineConfig, ReplicaConfig
```

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `connection_string` | `str` | required | Database connection URL |
| `weight` | `int` | `1` | Stored configuration; selectors do not apply weights |
| `name` | `str` | `""` | Human-readable label |

---

## How Routing Works

### Automatic Decision Flow

The `RoutingSyncSession.get_bind()` method (also used under the hood by `RoutingAsyncSession`) follows this priority:

1. **Execution options**: `clause._execution_options["bind_group"]` if set on the statement.
2. **Context variable**: `bind_group_var` if set via `use_bind_group()`.
3. **Force/sticky primary**: If `force_primary_var` or `stick_to_primary_var` is set.
4. **Write detection**: INSERT, UPDATE, DELETE, flush, or `FOR UPDATE` clause routes to default group.
5. **Default**: Everything else routes to the read group.

### Read-Your-Writes Consistency

When `sticky_after_write=True` (the default), after the first write in a context, all subsequent operations (including reads) are routed to the primary until:

- `session.commit()` is called (if `reset_stickiness_on_commit=True`)
- `session.rollback()` is called
- `reset_routing_context()` is called manually

This prevents read-after-write inconsistency where a replica has not yet replicated the change.

---

## Selector Strategies

```python
from advanced_alchemy.routing import RandomSelector, RoundRobinSelector
```

| Strategy | Enum | Behavior |
| --- | --- | --- |
| `RoundRobinSelector` | `RoutingStrategy.ROUND_ROBIN` | Cycles through replicas in order (thread-safe) |
| `RandomSelector` | `RoutingStrategy.RANDOM` | Picks a random replica each time |

```python
from advanced_alchemy.config.routing import RoutingConfig, RoutingStrategy

routing = RoutingConfig(
    engines={
        "default": ["postgresql+asyncpg://primary/app"],
        "read": ["postgresql+asyncpg://replica/app"],
    },
    routing_strategy=RoutingStrategy.RANDOM,
)
```

Both selectors raise `RuntimeError` if no engines are configured for the selected group.

---

## Context Managers for Explicit Control

### Force Primary (All Operations)

```python
from advanced_alchemy.routing import primary_context

with primary_context():
    user = await repo.get(user_id)
    orders = await order_repo.get_many()
```

Use this when you need read-your-writes consistency for a specific code path.

### Allow Replica Reads (Override Stickiness)

After a write, stickiness normally forces reads to primary. `replica_context` temporarily allows reads to go to replicas (note: may observe replication lag).

```python
from advanced_alchemy.routing import replica_context

await repo.add(new_user)

with replica_context():
    all_users = await repo.get_many()
```

### Route to a Named Group

```python
from advanced_alchemy.routing import use_bind_group

with use_bind_group("analytics"):
    report_data = await analytics_repo.get_many()
```

### Reset Routing State

```python
from advanced_alchemy.routing import reset_routing_context

reset_routing_context()
```

This is normally called automatically after commit/rollback.

---

## Session Maker Usage

### Async

```python
from advanced_alchemy.config.routing import RoutingConfig
from advanced_alchemy.routing import RoutingAsyncSessionMaker
from sqlalchemy import select

maker = RoutingAsyncSessionMaker(
    routing_config=RoutingConfig(
        engines={
            "default": ["postgresql+asyncpg://primary/app"],
            "read": ["postgresql+asyncpg://replica1/app"],
        },
    ),
    engine_config={"pool_size": 20, "max_overflow": 10},
    session_config={"expire_on_commit": False},
)

async with maker() as session:
    result = await session.execute(select(User))

primary = maker.primary_engine
replicas = maker.replica_engines
await maker.close_all()
```

### Sync

```python
from advanced_alchemy.config.routing import RoutingConfig
from advanced_alchemy.routing import RoutingSyncSessionMaker
from sqlalchemy import select

maker = RoutingSyncSessionMaker(
    routing_config=RoutingConfig(
        engines={
            "default": ["postgresql://primary/app"],
            "read": ["postgresql://replica1/app"],
        },
    ),
)

session = maker()
result = session.execute(select(User))
maker.close_all()
```

### Disposing Session Makers & Listener Caveat

`advanced_alchemy.routing` exports `dispose_session_maker_async(session_maker)` and `dispose_session_maker_sync(session_maker)`, which invoke `close_all()` when given a `RoutingAsyncSessionMaker` / `RoutingSyncSessionMaker` (disposing both primary and replica engines) and are no-ops for standard SQLAlchemy session makers. The Starlette/FastAPI and Sanic extensions call these helpers automatically during shutdown. `RoutingSyncSessionMaker.session_maker` is the sole public property (`1.13.0b5` removed the unreleased legacy alias). `RoutingConfig`, `EngineConfig`, and `GenericSQLAlchemyConfig` redact connection-string credentials in `repr()`, and `SQLAlchemy*Config(encryption_key=...)` scopes encryption keys per engine dialect including routing engines.

> **Session Listeners with `routing_config`**: Because `RoutingAsyncSessionMaker` and `RoutingSyncSessionMaker` are custom callable classes rather than `async_sessionmaker` / `sessionmaker` subclasses, `SQLAlchemyAsyncConfig.create_session_maker()` / `SQLAlchemySyncConfig.create_session_maker()` skips automatic session-scoped event listener registration (`touch_updated_timestamp`, `FileObjectListener`, `CacheListener`) when `routing_config` is enabled. If your routed sessions rely on those listeners, register them on `RoutingSyncSession` or the underlying `Session` class explicitly.

---

## Integration with SQLAlchemyAsyncConfig

The config object handles session maker creation automatically:

```python
from advanced_alchemy.config import SQLAlchemyAsyncConfig
from advanced_alchemy.config.routing import RoutingConfig
from sqlalchemy import insert, select

db_config = SQLAlchemyAsyncConfig(
    routing_config=RoutingConfig(
        engines={
            "default": ["postgresql+asyncpg://primary/app"],
            "read": ["postgresql+asyncpg://replica/app"],
        },
    ),
)

async with db_config.get_session() as session:
    users = await session.execute(select(User))
    await session.execute(insert(User).values(name="Alice"))
    await session.commit()
```

Alembic migrations always use the primary connection string extracted from the routing config.

---

## Cache Integration with Replicas

When using both caching and routing, entity cache keys are namespaced by `bind_group` to prevent data leaks between database shards:

- With bind_group: `{prefix}{model_name}:{bind_group}:get:{entity_id}`
- Without bind_group: `{prefix}{model_name}:get:{entity_id}`

This is handled automatically by `CacheManager` when `bind_group` is passed.

---

## Best Practices

- **Always use `sticky_after_write=True`** (the default) to prevent read-after-write inconsistency.
- Use `primary_context()` sparingly -- only when you truly need to bypass replicas for a specific read.
- Use `replica_context()` with caution -- you are opting into eventual consistency.
- Prefer `RoutingStrategy.ROUND_ROBIN` for even load distribution across replicas.
- Set pool sizes per-engine via `engine_config` to match your replica capacity.
- Call `close_all()` on the session maker during application shutdown to properly release connections.
