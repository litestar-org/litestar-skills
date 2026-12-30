# Caching Integration

- [Configuration (`CacheConfig`)](#configuration-cacheconfig)
- [Automatic Repository Behavior and Keys](#automatic-repository-behavior-and-keys)
- [Automatic Invalidation and Listener Flags](#automatic-invalidation-and-listener-flags)
- [Serialization](#serialization)
- [Custom `region_factory` Without `dogpile.cache` (`1.13+`)](#custom-region_factory-without-dogpilecache-113)

Optional dependency: `pip install 'advanced-alchemy[dogpile]'`. Without `dogpile.cache`, `CacheManager` falls back to `NullRegion` (all reads return `NO_VALUE`, writes/deletes are no-ops).

## Configuration (`CacheConfig`)

| Field | Default | Description |
| --- | --- | --- |
| `backend` | `"dogpile.cache.null"` | `dogpile.cache.{null,memory,redis,memcached,dbm}` |
| `expiration_time` | `3600` | TTL in seconds (`-1` = no expiry) |
| `arguments` | `{}` | Backend kwargs (e.g. Redis `host`, `port`, `db`, `distributed_lock`) |
| `key_prefix` | `"aa:"` | Key namespace prefix |
| `enabled` | `True` | Set `False` to disable without removing config |
| `serializer` / `deserializer` | `None` | Custom callables (default: JSON over columns) |
| `region_factory` | `None` | Custom region builder (bypasses `dogpile.cache`) |

```python
from advanced_alchemy.cache import CacheConfig
from advanced_alchemy.config import SQLAlchemyAsyncConfig

db_config = SQLAlchemyAsyncConfig(
    connection_string="postgresql+asyncpg://user:pass@localhost/app",
    cache_config=CacheConfig(
        backend="dogpile.cache.redis",
        expiration_time=600,
        arguments={"host": "localhost", "port": 6379, "db": 0, "distributed_lock": True},
    ),
)
```

Config setup creates `CacheManager`, stores it in `session.info`, and registers session-maker-scoped listeners (`AsyncCacheListener` / `SyncCacheListener`).

## Automatic Repository Behavior and Keys

You rarely call `CacheManager` directly:

- `get()` checks cache first and populates on miss (with singleflight stampede protection).
- `get_many()` / `get_many_and_count()` hash the canonicalized query payload together with the model's `version` token.
- `create()`, `update()`, `delete()`, `get_and_update()`, and `get_or_upsert()` queue invalidations before `auto_commit` flush/commit using the resolved primary key (`1.13+`).

Key structure:

- Entity: `{prefix}{model_name}:get:{entity_id}` (or `{prefix}{model_name}:{bind_group}:get:{entity_id}` when routed)
- List: `{prefix}{model_name}:{method}:{sha256_digest}` (`get_many` / `get_many_and_count`)
- Version token: `{prefix}{model_name}:version`

## Automatic Invalidation and Listener Flags

On commit, listeners bump model version tokens and delete entity entries; on rollback, pending invalidations are discarded.

- Manual global registration (only outside config setup): `setup_cache_listeners()`.
- Disable per session: `session.info["enable_cache_listener"] = False`.
- Disable per engine (`1.13+` honors `Engine.execution_options()`): `execution_options={"enable_cache_listener": False}`.

## Serialization

`default_serializer` / `default_deserializer` (in `advanced_alchemy.cache.serializers`) encode column values (not relationships) as JSON. Deserialized instances are detached — accessing lazy relationships raises `DetachedInstanceError` unless merged via `session.merge()`.

```python
from typing import Any, TypeVar
import msgspec
from advanced_alchemy.cache import CacheConfig
from sqlalchemy import inspect as sa_inspect

T = TypeVar("T")


def msgpack_serializer(model: Any) -> bytes:
    mapper = sa_inspect(model.__class__)
    return msgspec.msgpack.encode({col.key: getattr(model, col.key) for col in mapper.columns})


def msgpack_deserializer(data: bytes, model_class: type[T]) -> T:
    return model_class(**msgspec.msgpack.decode(data))


cache_config = CacheConfig(
    backend="dogpile.cache.redis",
    serializer=msgpack_serializer,
    deserializer=msgpack_deserializer,
)
```

## Custom `region_factory` Without `dogpile.cache` (`1.13+`)

In `1.13+` prerelease, `advanced_alchemy.cache` exports `DOGPILE_CACHE_INSTALLED`, `NO_VALUE`, `NullRegion`, `SyncCacheRegionProtocol`, and `AsyncCacheRegionProtocol` directly (not from `.cache.manager`). `NO_VALUE` matches cache misses regardless of whether `dogpile.cache` is installed.

```python
# pragma: prerelease-example
from advanced_alchemy.cache import (
    AsyncCacheRegionProtocol,
    CacheConfig,
    NO_VALUE,
    NullRegion,
    SyncCacheRegionProtocol,
)


def my_region_factory(config: CacheConfig) -> SyncCacheRegionProtocol:
    return MyCustomRegion(ttl=config.expiration_time)


cache_config = CacheConfig(region_factory=my_region_factory, expiration_time=300)
```

Regions implement `get()`, `set()`, `delete()`, `invalidate()`, and optionally `get_or_create()`, returning `NO_VALUE` on miss.
