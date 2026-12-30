# Dishka Integration

- [Scopes & Providers](#scopes--providers)
- [Config-Backed Services (Avoid Pool Starvation)](#config-backed-services-avoid-pool-starvation)
- [`FromDishka as Inject` & Handler Wiring](#fromdishka-as-inject--handler-wiring)
- [Litestar App Setup](#litestar-app-setup)

Use Litestar's built-in `Provide` (see the `litestar` skill) for simple single-pool apps. Use Dishka when you need explicit `APP` / `REQUEST` / `SESSION` scopes, lifecycle hooks, or a shared provider graph across Litestar and background workers.

Do not use `from __future__ import annotations` in Dishka provider modules because Dishka inspects `@provide` signatures at runtime.

## Scopes & Providers

| Scope | Use for | Lifetime |
| --- | --- | --- |
| `Scope.APP` | `ChannelsBackend`, config objects, `SQLFileLoader`, caches | App startup to exit |
| `Scope.REQUEST` | DB sessions, domain services | One HTTP request |
| `Scope.SESSION` | WebSocket connections (`with_websocket_request`) | `ws.accept()` to `ws.close()` |

```python
from collections.abc import AsyncIterator
from dishka import Provider, Scope, provide
from litestar import Litestar
from litestar.channels import ChannelsPlugin
from litestar.channels.backends.base import ChannelsBackend
from sqlspec.adapters.asyncpg import AsyncpgConfig
from sqlspec.driver import AsyncDriverAdapterBase
from sqlspec.extensions.events import AsyncEventChannel
from sqlspec.extensions.litestar.channels import SQLSpecChannelsBackend

from app.domains.orders.services import OrderService
from app.lib.db import db, db_manager


class LitestarPersistenceProvider(Provider):
    @provide(scope=Scope.REQUEST)
    async def provide_driver(self) -> AsyncIterator[AsyncDriverAdapterBase]:
        async with db_manager.provide_session(db) as driver:
            yield driver


class DomainServiceProvider(Provider):
    scope = Scope.REQUEST

    @provide
    def provide_order_service(self, driver: AsyncDriverAdapterBase) -> OrderService:
        return OrderService(driver)


class AppSingletonsProvider(Provider):
    @provide(scope=Scope.APP)
    def provide_channels_backend(self, app: Litestar) -> ChannelsBackend:
        return app.channels._backend


def create_channels_plugin(channels_db: AsyncpgConfig) -> ChannelsPlugin:
    backend = SQLSpecChannelsBackend(AsyncEventChannel(channels_db), output_queue_capacity=1024)
    return ChannelsPlugin(backend=backend, arbitrary_channels_allowed=True, create_ws_route_handlers=False)
```

## Config-Backed Services (Avoid Pool Starvation)

Holding a request-scoped `AsyncDriverAdapterBase` across slow non-DB work (Argon2 hashing, object uploads, LLM streaming) starves the pool. Instead:

1. Set `extension_config={"litestar": {"disable_di": True, "manage_lifespan": True}}` so `SQLSpecPlugin` skips duplicate DI registration while still closing pools on shutdown.
2. Provide `AsyncpgConfig` and `SQLFileLoader` at `Scope.APP` and config-backed services at `Scope.REQUEST`.

```python
from dishka import Provider, Scope, provide
from sqlspec.adapters.asyncpg import AsyncpgConfig
from sqlspec.loader import SQLFileLoader

from app.config import db, db_manager
from app.domains.orders.services import OrderService


class CorePersistenceProvider(Provider):
    @provide(scope=Scope.APP)
    def provide_app_db(self) -> AsyncpgConfig:
        return db

    @provide(scope=Scope.APP)
    def provide_sql_loader(self) -> SQLFileLoader:
        return db_manager.loader


class ConfigBackedServiceProvider(Provider):
    scope = Scope.REQUEST

    @provide
    def provide_order_service(self, app_db: AsyncpgConfig, loader: SQLFileLoader) -> OrderService:
        return OrderService(app_db=app_db, loader=loader)
```

## `FromDishka as Inject` & Handler Wiring

Re-export `FromDishka as Inject` and `inject` from `app/lib/di.py`, then pair with `NamedDependency[SkipValidation[list[FilterTypes]]]` (Litestar >= 2.24; replaces deprecated `Dependency(skip_validation=True)`):

```python
from dishka.integrations.litestar import FromDishka as Inject, inject
from litestar import get
from litestar.di import NamedDependency
from litestar.params import SkipValidation
from sqlspec.core import OffsetPagination
from sqlspec.core.filters import FilterTypes

from app.domains.orders.services import OrderService
from app.schemas import Order


@get("/orders", dependencies=dependencies, operation_id="ListOrders")
@inject
async def list_orders(
    orders_service: Inject[OrderService],
    filters: NamedDependency[SkipValidation[list[FilterTypes]]],
) -> OffsetPagination[Order]:
    return await orders_service.list_orders(*filters)
```

## Litestar App Setup

```python
from dishka import make_async_container
from dishka.integrations.litestar import setup_dishka
from litestar import Litestar

container = make_async_container(DomainServiceProvider(), LitestarPersistenceProvider(), AppSingletonsProvider())
app = Litestar(route_handlers=[...])
setup_dishka(container, app)
```

`setup_dishka` registers a shutdown hook that calls `container.close()`. See [service-patterns.md](service-patterns.md) and [observability.md](observability.md) for service helpers and SQL observers.
