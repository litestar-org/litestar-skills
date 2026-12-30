# Dependency Injection: `Provide`, `NamedDependency`, and Dishka

Contents:

- [Built-in DI (`Provide`) Rules](#built-in-di-provide-rules)
- [Generator Cleanup and the Optional-Init Trap](#generator-cleanup-and-the-optional-init-trap)
- [Layered Resolution, `NamedDependency`, and `SkipValidation`](#layered-resolution-nameddependency-and-skipvalidation)
- [Dishka Integration (`dishka.integrations.litestar`)](#dishka-integration-dishkaintegrationslitestar)
- [When to Scale Up](#when-to-scale-up)

Use `Provide()` for small and medium apps; move to Dishka only when you need explicit multi-scope lifetimes (`APP` / `SESSION` / `REQUEST`) across HTTP, WebSockets, CLI, and workers.

## Built-in DI (`Provide`) Rules

`Provide(dependency, use_cache=False, sync_to_thread=None)`:

| Provider Callable | `sync_to_thread` | `use_cache` |
| --- | --- | --- |
| `async def fn(...) -> T` | Leave `None` (`True`/`False` warns) | `False` (per-request DAG) or `True` (app singleton) |
| `def fn(...) -> T` or `class Cls` | **Required**: `True` (blocking) or `False` (inline) | `False` or `True` |
| `async def gen(...) -> AsyncGenerator[T, None]` | Leave `None` | **Must be `False`** (`True` raises `ImproperlyConfiguredException`) |
| `def gen(...) -> Generator[T, None, None]` | Leave `None` | **Must be `False`** (`True` raises `ImproperlyConfiguredException`) |

- **Per-request DAG vs `use_cache=True`**: within one request, `KwargsModel` runs independent dependencies in parallel via `anyio.create_task_group()` and deduplicates shared keys automatically even with `use_cache=False`. `use_cache=True` caches the first value on `Provide.value` for the **entire app lifetime**; never set it on DB sessions or request-derived objects.

## Generator Cleanup and the Optional-Init Trap

Use `yield` generators for teardown. On normal exit, `DependencyCleanupGroup` closes generators concurrently in reverse order; on exception, it calls `gen.throw`/`athrow` sequentially (bundling cleanup errors into `ExceptionGroup`).

```python
from collections.abc import AsyncGenerator

from litestar.di import NamedDependency, Provide
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def provide_tx_session(
    session_maker: NamedDependency[async_sessionmaker[AsyncSession]],
) -> AsyncGenerator[AsyncSession, None]:
    async with session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


class ExportClient:
    def __init__(self, timeout: float = 10.0) -> None:
        self.timeout = timeout


def provide_export_client() -> ExportClient:
    return ExportClient(timeout=15.0)


dependencies = {
    "db_session": Provide(provide_tx_session),
    "export_client": Provide(provide_export_client, sync_to_thread=False),
}
```

**Trap — `Provide(ServiceClass)`**: passing a class directly inspects `__init__`, so any default parameter not matching a dependency key or reserved kwarg (like `timeout: float = 10.0`) leaks as a public HTTP query parameter in OpenAPI. Always wrap classes with optional non-dependency defaults in a provider factory (or Dishka `@provide`).

## Layered Resolution, `NamedDependency`, and `SkipValidation`

Dependencies resolve top-down (`Litestar -> Router -> Controller -> Handler`); matching inner keys override outer keys. Registering the same `Provide` instance under two *different* keys in one chain raises `ImproperlyConfiguredException`. Keys must be disjoint from path params, aliased params, and `RESERVED_KWARGS`. If both a dependency and handler consume `data`, annotations and media types must match.

Annotate every injected parameter with `NamedDependency[T]` (`litestar.di`). Wrap arbitrary or union types (like `list[FilterTypes]`) in `NamedDependency[SkipValidation[T]]` (`SkipValidation` from `litestar.params`) because a `SignatureModel` validation failure on a dependency raises `500 InternalServerException`, not `400`.

- Missing provider raises `ImproperlyConfiguredException` at startup unless optional or defaulted.
- Deprecated (removed in 3.0): `litestar.params.Dependency`, `DependencyKwarg`, implicit name-matched dependencies, and untyped reserved kwargs.
- Tests have no `app.dependency_overrides`; pass replacement `dependencies` to a fresh app or `create_async_test_client` (see [testing.md](testing.md)).

## Dishka Integration (`dishka.integrations.litestar`)

1. `setup_dishka(container, app)` wraps `app.asgi_handler` at the outermost ASGI boundary and stores `app.state.dishka_container`. HTTP enters `Scope.REQUEST` (`request.state.dishka_container`); WebSockets enter `Scope.SESSION` (`socket.state.dishka_container`).
2. `LitestarProvider()` binds `Request` (`Scope.REQUEST`) and `WebSocket` (`Scope.SESSION`) via `from_context`.
3. Every handler using `FromDishka[T]` must be registered on a `DishkaRouter` (recommended) or decorated with `@inject` / `@inject_websocket` **below** `@get` / `@websocket_listener`.

```python
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from dishka import AsyncContainer, Provider, Scope, make_async_container, provide
from dishka.integrations.litestar import (
    DishkaRouter,
    FromDishka as Inject,
    LitestarProvider,
    inject_websocket,
    setup_dishka,
)
from litestar import Controller, Litestar, Request, get, websocket_listener
from litestar.connection import ASGIConnection
from litestar.params import FromPath


class ItemService:
    async def get(self, item_id: UUID) -> dict[str, str]:
        return {"id": str(item_id)}


class AppProvider(Provider):
    @provide(scope=Scope.REQUEST)
    async def provide_item_service(self, request: Request) -> AsyncIterator[ItemService]:
        _ = request
        yield ItemService()


class ItemController(Controller):
    path = "/items"

    @get("/{item_id:uuid}")
    async def get_item(self, item_id: FromPath[UUID], svc: Inject[ItemService]) -> dict[str, str]:
        return await svc.get(item_id)


@websocket_listener("/ws/items")
@inject_websocket
async def ws_items(data: dict[str, str], container: Inject[AsyncContainer]) -> dict[str, str]:
    async with container() as req_container:
        _ = await req_container.get(ItemService)
    return {"echo": data.get("msg", "")}


@asynccontextmanager
async def with_lookup_scope(connection: ASGIConnection) -> AsyncIterator[AsyncContainer]:
    """Short-lived Scope.REQUEST container so auth/guard DB lookups release connections immediately."""
    root: AsyncContainer = connection.app.state.dishka_container
    async with root(scope=Scope.REQUEST) as lookup:
        yield lookup


@asynccontextmanager
async def lifespan(app: Litestar) -> AsyncGenerator[None, None]:
    yield
    await app.state.dishka_container.close()


container = make_async_container(AppProvider(), LitestarProvider())
app = Litestar(
    route_handlers=[DishkaRouter(path="/api", route_handlers=[ItemController, ws_items])],
    lifespan=[lifespan],
)
setup_dishka(container=container, app=app)
```

Dishka notes:

- Avoid `from __future__ import annotations` in `Provider` modules; keep `FromDishka` parameter imports at runtime in controllers (`get_type_hints` runs at startup).
- On `AsyncContainer`, `container.get_sync(DepType)` retrieves cached/sync deps from sync code.
- Never annotate `FromDishka[T] | None = None`; use `cast("Any", None)` for direct `.fn(...)` unit calls.
- `DishkaRouter.register` mutates `Controller.get_route_handlers` in place; isolate unit tests accordingly (see [testing.md](testing.md)).
- Use `with_lookup_scope(connection)` inside auth callbacks or guards so DB connections close right after verification instead of staying open across streaming or body parsing.

For `litestar-autowire`, set `AutowireConfig(domain_packages=[...], integrations=["dishka"])` to use `DishkaRouter` automatically.

## When to Scale Up

| Symptom | `Provide()` | Dishka |
| --- | --- | --- |
| `<10` deps, flat graph, request-only lifetimes | Yes | — |
| `APP` + `SESSION` (WS) + `REQUEST` scopes | — | Yes |
| Shared services across HTTP, CLI, and workers | — | Yes |
| Modular type-based `Provider` classes | — | Yes |

See [services-and-repos.md](services-and-repos.md) and [plugins.md](plugins.md).
