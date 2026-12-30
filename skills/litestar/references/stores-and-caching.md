# Stores Registry and Response Caching

Contents:

- [Key-Value Stores and `StoreRegistry`](#key-value-stores-and-storeregistry)
- [Database `Store` for Sessions](#database-store-for-sessions)
- [HTTP Response Caching (`ResponseCacheConfig`)](#http-response-caching-responsecacheconfig)

## Key-Value Stores and `StoreRegistry`

Registered stores join the `Litestar` lifespan automatically and back response caching, server-side sessions, rate limits, and app code.

| Store | Import | Use |
| --- | --- | --- |
| `MemoryStore` | `litestar.stores.memory.MemoryStore` | Dev, tests, single-worker only. |
| `FileStore` | `litestar.stores.file.FileStore` | Local single-host persistence (`create_directories=True`). |
| `RedisStore` | `litestar.stores.redis.RedisStore` | Multi-worker production (`litestar[redis]`). |
| `ValkeyStore` | `litestar.stores.valkey.ValkeyStore` | Multi-worker production (`litestar[valkey]`). |

Use `RedisStore.with_client(...)` / `ValkeyStore.with_client(...)` so Litestar closes the client on shutdown (`handle_client_shutdown=True`; passing `redis=client` directly leaves ownership with you). Set `default_factory=root_store.with_namespace` on `StoreRegistry` to isolate `"sessions"`, `"response_cache"`, and `"rate_limit"` keys automatically.

```python
from pathlib import Path

from litestar import Litestar, Request, get
from litestar.datastructures import State
from litestar.stores.file import FileStore
from litestar.stores.memory import MemoryStore
from litestar.stores.redis import RedisStore
from litestar.stores.registry import StoreRegistry

redis_root = RedisStore.with_client(url="redis://localhost:6379/0", namespace="LITESTAR")
stores = StoreRegistry(
    stores={"memory": MemoryStore(), "files": FileStore(path=Path("/tmp/litestar-store"), create_directories=True)},
    default_factory=redis_root.with_namespace,
)


@get("/cache-probe")
async def cache_probe(request: Request[object, object, State]) -> dict[str, str | None]:
    store = request.app.stores.get("custom")
    await store.set("probe", "active", expires_in=60)
    raw = await store.get("probe", renew_for=30)
    return {"value": raw.decode("utf-8") if raw else None}


app = Litestar(route_handlers=[cache_probe], stores=stores)
```

`Store` methods: `set(key, value, expires_in=None)`, `get(key, renew_for=None) -> bytes | None`, `delete(key)`, `delete_all()`, `exists(key) -> bool`, `expires_in(key) -> int | None` (`-1` when no expiry).

## Database `Store` for Sessions

For Postgres-only stacks without Redis/Valkey, implement `litestar.stores.base.Store` (`set`, `get`, `delete`, `delete_all`, `exists`, `expires_in`) and wire it under `"sessions"` with `ServerSideSessionConfig(store="sessions", key="__Host-session", secure=True, httponly=True, samesite="lax", renew_on_access=True)`.

## HTTP Response Caching (`ResponseCacheConfig`)

```python
from litestar import Litestar, Request, get
from litestar.config.response_cache import CACHE_FOREVER, ResponseCacheConfig, default_cache_key_builder
from litestar.params import FromPath
from litestar.stores.memory import MemoryStore


def tenant_key(request: Request[object, object, object]) -> str:
    return f"{request.headers.get('x-tenant-id', 'public')}:{default_cache_key_builder(request)}"


cache_config = ResponseCacheConfig(default_expiration=120, key_builder=tenant_key, store="response_cache")


@get("/catalog", cache=True)
async def list_catalog() -> list[str]:
    return ["item-a"]


@get("/catalog/{slug:str}", cache=300, cache_key_builder=default_cache_key_builder)
async def get_item(slug: FromPath[str]) -> dict[str, str]:
    return {"slug": slug}


@get("/manifest", cache=CACHE_FOREVER)
async def get_manifest() -> dict[str, str]:
    return {"version": "1"}


app = Litestar(
    route_handlers=[list_catalog, get_item, get_manifest],
    stores={"response_cache": MemoryStore()},
    response_cache_config=cache_config,
)
```

Only `2xx` responses are cached by default. Include tenant, user, or locale headers in `key_builder` whenever responses vary by scope. Use `RedisStore`/`ValkeyStore` for `"response_cache"` in multi-worker production.
