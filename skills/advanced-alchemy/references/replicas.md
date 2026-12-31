# Read Replica and Routing Configuration

- [Configuration (`RoutingConfig`)](#configuration-routingconfig)
- [Routing Decision Flow and Consistency](#routing-decision-flow-and-consistency)
- [Selectors and Context Managers](#selectors-and-context-managers)
- [Session Makers, Disposal, and Listeners](#session-makers-disposal-and-listeners)
- [Best Practices](#best-practices)

## Configuration (`RoutingConfig`)

Configure named engine groups via `engines={...}`. Legacy `primary_connection_string` and `read_replicas` emit `DeprecationWarning` in `1.13+` (removed in 2.0). Never pass both `connection_string` and `routing_config` on the same `SQLAlchemy*Config`.

```python
from advanced_alchemy.config import SQLAlchemyAsyncConfig
from advanced_alchemy.config.routing import EngineConfig, RoutingConfig, RoutingStrategy

db_config = SQLAlchemyAsyncConfig(
    routing_config=RoutingConfig(
        engines={
            "default": [
                EngineConfig(connection_string="postgresql+asyncpg://user:pass@primary:5432/app", name="primary")
            ],
            "read": [
                "postgresql+asyncpg://user:pass@replica1:5432/app",
                "postgresql+asyncpg://user:pass@replica2:5432/app",
            ],
            "analytics": ["postgresql+asyncpg://user:pass@warehouse:5432/analytics"],
        },
        default_group="default",
        read_group="read",
        routing_strategy=RoutingStrategy.ROUND_ROBIN,
    ),
)
```

`RoutingConfig` fields: `engines`, `default_group` (`"default"`), `read_group` (`"read"`), `routing_strategy` (`ROUND_ROBIN` / `RANDOM`), `enabled` (`True`), `sticky_after_write` (`True`), `reset_stickiness_on_commit` (`True`). `EngineConfig` (`ReplicaConfig` alias) accepts `connection_string`, `weight=1` (stored only; selectors ignore weights), and `name=""`. Connection-string credentials are redacted in `repr()` (`1.13+`).

## Routing Decision Flow and Consistency

`RoutingSyncSession.get_bind()` resolves targets in order:

1. Statement `execution_options["bind_group"]`
2. Context variable from `use_bind_group()`
3. `primary_context()` or active write stickiness
4. Write detection (`INSERT`, `UPDATE`, `DELETE`, `MERGE` / `is_dml is True` in `1.13+`, flush, `FOR UPDATE`) -> `default_group`
5. Otherwise -> `read_group`

**Read-your-writes & pending-write guard (`1.13+`)**: With `sticky_after_write=True`, reads after a write stay on primary until `commit()` (when `reset_stickiness_on_commit=True`), `rollback()`, or `reset_routing_context()`. `commit()` / `rollback()` resets stickiness only (`1.13+`). Switching writer groups while the session holds pending changes is rejected — flush in the original group or use separate sessions.

## Selectors and Context Managers

- `RoundRobinSelector` (`RoutingStrategy.ROUND_ROBIN`, thread-safe) and `RandomSelector` (`RoutingStrategy.RANDOM`). Both raise `RuntimeError` if the target group has no engines.
- Context managers from `advanced_alchemy.routing`:

```python
from advanced_alchemy.routing import (
    primary_context,
    replica_context,
    reset_routing_context,
    use_bind_group,
)

with primary_context():
    user = await repo.get(user_id)

with replica_context():
    all_users = await repo.get_many()

with use_bind_group("analytics"):
    report_rows = await analytics_repo.get_many()

reset_routing_context()
```

When caching is also enabled, entity cache keys include `bind_group` (`{prefix}{model_name}:{bind_group}:get:{entity_id}`) to prevent cross-shard leaks.

## Session Makers, Disposal, and Listeners

```python
from advanced_alchemy.routing import (
    RoutingAsyncSessionMaker,
    RoutingSyncSessionMaker,
    dispose_session_maker_async,
    dispose_session_maker_sync,
)

maker = RoutingAsyncSessionMaker(
    routing_config=db_config.routing_config,
    engine_config={"pool_size": 20, "max_overflow": 10},
    session_config={"expire_on_commit": False},
)
async with maker() as session:
    ...
await dispose_session_maker_async(maker)
```

- `RoutingSyncSessionMaker.session_maker` is the sole public property (`1.13+` dropped the legacy alias).
- `dispose_session_maker_async()` / `dispose_session_maker_sync()` call `close_all()` on routing makers and no-op on standard session makers.
- In `1.13+`, `SQLAlchemyAsyncConfig.create_session_maker()` registers file, timestamp, and cache listeners on `sync_sessionmaker(class_=RoutingSyncSession)` automatically, registers engine-scoped `encryption_key` across every routed engine, and raises `ImproperConfigurationError` if `AsyncSessionConfig.sync_session_class` is combined with `routing_config`.

## Best Practices

- Keep `sticky_after_write=True` unless a read path explicitly opts into eventual consistency via `replica_context()`.
- Alembic migrations always target the primary URL from `routing_config`.
- Size pools via `engine_config` to match replica capacity and dispose makers during shutdown.
