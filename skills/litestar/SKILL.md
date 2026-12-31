---
name: litestar
description: "Litestar 2.25 core apps: routes, DTOs, DI, guards, middleware, plugins, channels, testing, and review. Use when building, testing, or reviewing Litestar apps. Don't use for standalone libs (sqlspec, advanced-alchemy, msgspec)."
license: MIT
user-invocable: false
disable-slash-command: true
---

Core **Litestar 2.25** patterns for building, testing, and reviewing ASGI apps.

## Rules

- **Match the project stack.** Inspect `pyproject.toml`, `litestar.toml`, and imports before coding: data layer (`advanced-alchemy` vs `sqlspec` vs raw SQLAlchemy), DI (`Provide` vs Dishka), settings (`dataclass` vs `pydantic-settings`), serialization (`msgspec.Struct` vs Pydantic), queues (`litestar-queues` vs `litestar-saq`), and auth (`JWTAuth`/`SessionAuth` vs `litestar-security`). Never mix competing stacks in one request path.
- **Upstream repo authority.** Inside an upstream Litestar package repo (`litestar`, `sqlspec`, `advanced-alchemy`, `msgspec`, etc.), that repo's source and tests override consumer skills.
- **Runtime defaults.** Use `async def` for I/O handlers (explicit `sync_to_thread=True|False` on sync handlers/providers), PEP 604 unions (`T | None`), and PEP 585 generics (`list[T]`, `dict[K, V]`). Default new wire schemas to `msgspec.Struct(..., rename="camel")`, or match Pydantic when present.
- **`from __future__ import annotations`.** Allowed in app code when runtime-inspected imports (`Request`, `NamedDependency`, `FromDishka`, `FromPath`, `FromQuery`, `JSONBody`, DTOs) stay at module top-level with `# noqa: TC001, TC002`. Omit in modules defining `msgspec.Struct`, SQLAlchemy `Mapped[...]`, Dishka `@provide`, or `@task`.
- **Explicit 2.25 markers.** Use `FromPath`, `FromQuery`, `FromHeader`, `FromCookie`, `JSONBody`/`RequestBody`/`MsgPackBody`/`MultipartBody`/`URLEncodedBody`, `RawBody`, `QueryParams`, `RequestCookies`, `NamedDependency[T]`, and `SkipValidation[T]`. Avoid implicit dependencies, unmarked `data: T`, untyped reserved kwargs, `litestar.params.Dependency`, `litestar.contrib.*`, `litestar.repository`, `StaticFilesConfig`, and deprecated `*PluginProtocol` bases.
- **Thin handlers & key traps.** Put auth in middleware/`litestar-security`, authorization in `Guard`s, SQL in services/repos, env reads in settings, domain errors in `exception_handlers`/`ProblemDetailsPlugin`, and jobs in `litestar-queues`/`litestar-saq` (not `asyncio.create_task()`). Wrap `Provide(ServiceClass)` in a factory when `__init__` has optional non-DI defaults. Never expose raw ORM models without DTO `exclude`/`include`. Register `SecurityPlugin` last, and never request `history > 0` on history-less Channels backends.
- **Tests.** Enter `AsyncTestClient`/`TestClient` via `async with`/`with` (session-scoped `anyio_backend="asyncio"`), override DI on fresh apps, and prefer official fakes (`MemoryChannelsBackend`, `MemoryStore`).

## Minimal Example

```python
import msgspec
from litestar import Controller, Litestar, get, post
from litestar.di import NamedDependency, Provide
from litestar.exceptions import NotFoundException
from litestar.params import FromPath, FromQuery, JSONBody
from litestar.status_codes import HTTP_201_CREATED


class Item(msgspec.Struct, rename="camel"):
    id: int
    name: str


class CreateItem(msgspec.Struct, rename="camel"):
    name: str


class ItemService:
    def __init__(self, timeout: float = 5.0) -> None:
        self.timeout = timeout

    async def fetch(self, item_id: int, locale: str) -> Item:
        if item_id <= 0:
            raise NotFoundException(f"Item {item_id} not found")
        return Item(id=item_id, name=f"Widget ({locale})")


def provide_item_service() -> ItemService:
    return ItemService(timeout=5.0)


class ItemController(Controller):
    path = "/items"
    dependencies = {"item_service": Provide(provide_item_service, sync_to_thread=False)}

    @get("/{item_id:int}")
    async def get_item(
        self,
        item_id: FromPath[int],
        item_service: NamedDependency[ItemService],
        locale: FromQuery[str] = "en",
    ) -> Item:
        return await item_service.fetch(item_id=item_id, locale=locale)

    @post("/", status_code=HTTP_201_CREATED)
    async def create_item(self, data: JSONBody[CreateItem]) -> Item:
        return Item(id=1, name=data.name)


app = Litestar(route_handlers=[ItemController])
```

## References

| When you need | Reference |
| --- | --- |
| `Litestar`, `AppConfig`, `ApplicationCore`, lifespan, `State` | [app-and-lifecycle.md](references/app-and-lifecycle.md) |
| CLI autodiscovery, `LITESTAR_*`, commands, `CLIPlugin`, `litestar.toml` | [cli-and-config.md](references/cli-and-config.md) |
| `@get`/`@post`/`@route`/`@asgi`, `Controller`, `Router`, layering | [handlers.md](references/handlers.md) |
| Path tokens, `From*`/`*Parameter`, body markers, reserved kwargs | [parameters.md](references/parameters.md) |
| Domain layout, Ruff `banned-api`, vertical slice | [layout.md](references/layout.md) |
| `MsgspecDTO`, `DataclassDTO`, `PydanticDTO`, `SQLAlchemyDTO`, `DTOData` | [dtos.md](references/dtos.md) |
| `OpenAPIConfig`, render plugins, `ResponseSpec`, security schemes | [openapi.md](references/openapi.md) |
| `Provide`, `NamedDependency`, `SkipValidation`, Dishka | [di-and-dishka.md](references/di-and-dishka.md) |
| `Guard`, `ASGIConnection`, `exclude_from_auth`, JWT/Session/OAuth2 | [auth-and-guards.md](references/auth-and-guards.md) |
| Middleware order, `ASGIMiddleware`, CORS/CSRF/rate limits/sessions | [middleware.md](references/middleware.md) |
| `HTTPException`, domain errors, `ProblemDetailsPlugin`, DB mapping | [exceptions.md](references/exceptions.md) |
| Plugin bases, `PluginRegistry`, built-ins, ordering, lazy init | [plugins.md](references/plugins.md) |
| `@websocket`, `@websocket_listener`, `@websocket_stream`, WS DI/guards | [websockets.md](references/websockets.md) |
| `ChannelsPlugin` backends, `ServerSentEvent`, `Stream`, `RealtimeEvent` | [channels-and-sse.md](references/channels-and-sse.md) |
| `@dataclass` + `get_env()` vs `pydantic-settings`, lazy `app/config.py` | [settings.md](references/settings.md) |
| `create_filter_dependencies`, offset/cursor pagination, filters | [filters-and-pagination.md](references/filters-and-pagination.md) |
| `SQLAlchemyAsyncRepositoryService` vs `SQLSpecAsyncService` | [services-and-repos.md](references/services-and-repos.md) |
| `LoggingConfig`, `StructlogPlugin`, OpenTelemetry, Prometheus | [logging-and-observability.md](references/logging-and-observability.md) |
| `StoreRegistry`, Redis/Valkey/File/Memory stores, response cache | [stores-and-caching.md](references/stores-and-caching.md) |
| `AsyncTestClient`, `TestClient`, DI overrides, `RequestFactory`, isolation | [testing.md](references/testing.md) |
| Stack-aware review checklist (DTOs, guards, DI, data, async, tests) | [review.md](references/review.md) |

Sibling skills: `msgspec`, `advanced-alchemy`, `sqlspec`, `litestar-security`, `litestar-autowire`, `litestar-vite`, `litestar-htmx`, `litestar-saq`, `litestar-queues`, `litestar-email`, `litestar-mcp`, `litestar-granian`, `litestar-deployment`, `litestar-docs`, `pytest-databases`, `polyfactory`.

Docs: <https://docs.litestar.dev/> | <https://github.com/litestar-org/litestar/tree/v2.25.0>
