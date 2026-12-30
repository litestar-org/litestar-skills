# Route Handlers, Controllers, Routers, and Layered Resolution

Contents:

- [HTTP Route Decorators and Rules](#http-route-decorators-and-rules)
- [`@asgi` Mounts](#asgi-mounts)
- [`Controller` and `Router`](#controller-and-router)
- [Layered Resolution](#layered-resolution)

## HTTP Route Decorators and Rules

Keep handlers thin: parse inputs, delegate to a service, return a DTO or `Response`. Place shared `path`, `dependencies`, `guards`, `tags`, `dto`, `return_dto`, and `middleware` on `Controller` or `Router`.

```python
from litestar import Controller, HttpMethod, delete, get, head, patch, post, put, route
from litestar.di import NamedDependency, Provide
from litestar.params import FromPath, JSONBody


@get("/items/{item_id:int}")
async def get_item(item_id: FromPath[int]) -> dict[str, int]:
    return {"id": item_id}


@post("/items")
async def create_item(data: JSONBody[dict[str, str]]) -> dict[str, str]:
    return data


@put("/items/{item_id:int}")
async def replace_item(item_id: FromPath[int], data: JSONBody[dict[str, str]]) -> dict[str, object]:
    return {"id": item_id, **data}


@patch("/items/{item_id:int}")
async def update_item(item_id: FromPath[int], data: JSONBody[dict[str, str]]) -> dict[str, object]:
    return {"id": item_id, **data}


@delete("/items/{item_id:int}")
async def remove_item(item_id: FromPath[int]) -> None:
    _ = item_id


@head("/items/{item_id:int}")
async def check_item(item_id: FromPath[int]) -> None:
    _ = item_id


@route(["/items/ping", "/v1/items/ping"], http_method=[HttpMethod.GET, HttpMethod.POST])
async def ping_items() -> dict[str, str]:
    return {"status": "ok"}
```

| Decorator | Default Status | Constraint |
| --- | --- | --- |
| `@get` | `200` | Cannot declare `data` (`ImproperlyConfiguredException`). |
| `@post` | `201` | Accepts `request_max_body_size`. |
| `@put` / `@patch` | `200` | Accepts `request_max_body_size`. |
| `@delete` | `204` | Must return `None` when status is `204` (set `status_code=200` to return a body). |
| `@head` | `200` | Must return `None` (or empty response / `File` / `ASGIFileResponse`). |
| `@route` | `201` (`POST`), `204` (`DELETE`), else `200` | Requires `http_method: HttpMethod \| Method \| Sequence[...]`. |

Key validation rules:

- Return type annotation is mandatory on every route handler (`ImproperlyConfiguredException`).
- Status codes `< 200`, `204`, or `304` require `-> None` (or `Response[None]`).
- Default `media_type` is `MediaType.TEXT` for `str`/`bytes`/`AnyStr` and `MediaType.JSON` otherwise.
- Sync (`def`) handlers must set `sync_to_thread=True` (blocking work) or `sync_to_thread=False` (inline); leaving `None` on sync or setting it on `async def` emits `LitestarWarning`.
- Do not subclass `@get`/`@post`/etc. (deprecated; functional decorators in 3.0).

Common `HTTPRouteHandler` kwargs:

- Routing/execution: `path`, `http_method` (`@route`), `status_code`, `media_type`, `sync_to_thread`, `background`, `name` (for `app.route_reverse`), `opt` (extra `**kwargs` merge into `opt`).
- Hooks/guards/middleware: `before_request`, `after_request`, `after_response`, `guards`, `middleware`, `exception_handlers`.
- DI/DTOs: `dependencies`, `dto`, `return_dto`, `type_encoders`, `type_decoders`, `signature_namespace`, `signature_types`, `request_class`, `response_class`, `request_max_body_size`.
- Caching/headers: `cache`, `cache_key_builder`, `cache_control`, `etag`, `response_headers`, `response_cookies`.
- OpenAPI: `tags`, `summary`, `description`, `response_description`, `responses`, `raises`, `deprecated`, `include_in_schema`, `security`, `operation_id`, `operation_class`.

## `@asgi` Mounts

```python
from litestar import asgi
from litestar.types import Receive, Scope, Send


@asgi("/sub-app", is_mount=True, copy_scope=True)
async def mounted_sub_app(scope: Scope, receive: Receive, send: Send) -> None:
    _ = (scope, receive, send)
```

Must be `async def`, accept `scope`, `receive`, `send`, and annotate `-> None`. `is_mount=True` matches sub-paths; `is_static=True` implies `is_mount=True`. Always pass `copy_scope=True` (or `False` when mutating scope intentionally); `None` emits `DeprecationWarning`.

## `Controller` and `Router`

Cluster controllers by domain, not HTTP method. Every `(path, http_method)` on a `Controller` must be unique (`ImproperlyConfiguredException`).

```python
from litestar import Controller, Router, get
from litestar.di import NamedDependency, Provide
from litestar.params import FromPath


class ItemService:
    async def list_all(self) -> list[str]:
        return ["a"]

    async def get(self, item_id: int) -> str:
        return f"item-{item_id}"


def provide_item_service() -> ItemService:
    return ItemService()


class ItemController(Controller):
    path = "/items"
    tags = ["Items"]
    dependencies = {"service": Provide(provide_item_service, sync_to_thread=False)}

    @get("/")
    async def list_items(self, service: NamedDependency[ItemService]) -> list[str]:
        return await service.list_all()

    @get("/{item_id:int}")
    async def get_item(self, item_id: FromPath[int], service: NamedDependency[ItemService]) -> str:
        return await service.get(item_id)


api_router = Router(path="/api", route_handlers=[ItemController])
```

`Router.register(value)` accepts `Controller` subclasses, nested `Router`s (deep-copied; self-registration raises `ImproperlyConfiguredException`), `WebsocketListener` subclasses, and decorated handlers. For domain-package auto-discovery, use sibling skill `litestar-autowire`.

## Layered Resolution

Attributes resolve along `Litestar -> Router(s) -> Controller -> Handler`:

| Strategy | Attributes | Behavior |
| --- | --- | --- |
| Override (innermost wins) | `before_request`, `after_request`, `after_response`, `dto`, `return_dto`, `request_class`, `response_class`, `websocket_class`, `request_max_body_size`, `include_in_schema`, `cache_control`, `etag` | Setting `dto=None` / `return_dto=None` disables an inherited DTO. Unset `return_dto` falls back to resolved `dto`. |
| Keyed merge | `dependencies`, `exception_handlers`, `opt`, `parameters`, `response_headers`, `response_cookies`, `type_encoders`, `signature_namespace` | Merged outer-to-inner; matching inner keys override outer keys. |
| Additive | `guards`, `middleware`, `tags`, `security`, `type_decoders` | Accumulated outer-to-inner (`tags` unique sorted union; `guards`/`middleware` run outer-to-inner). |

See [parameters.md](parameters.md), [layout.md](layout.md), [auth-and-guards.md](auth-and-guards.md), and [filters-and-pagination.md](filters-and-pagination.md).
