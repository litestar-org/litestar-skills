# App Composition, Lifecycle, State, and 2.25 Contracts

Contents:

- [`Litestar` and `AppConfig` Parameters](#litestar-and-appconfig-parameters)
- [`ApplicationCore` + `create_app()`](#applicationcore--create_app)
- [Lifecycle Execution Order](#lifecycle-execution-order)
- [`State` and `ImmutableState`](#state-and-immutablestate)
- [2.22–2.25 Explicit Declaration Contracts](#222225-explicit-declaration-contracts)

## `Litestar` and `AppConfig` Parameters

Keep `Litestar(...)` thin and declarative. Mount static files via `create_static_files_router(path=..., directories=[...])` inside `route_handlers` (`StaticFilesConfig` is deprecated).

| Category | Parameters | Key Behavior |
| --- | --- | --- |
| Routing & Static | `route_handlers`, `path` | Base path wraps all handlers; use `create_static_files_router` for static files. |
| Plugins & DI | `plugins`, `dependencies`, `signature_namespace`, `signature_types` | Prefer `InitPlugin` / `CLIPlugin` and `NamedDependency[T]`. |
| Security & Middleware | `guards`, `middleware`, `cors_config`, `csrf_config`, `allowed_hosts`, `compression_config`, `security` | Built-in configs auto-register their middleware. |
| Lifespan & Hooks | `lifespan`, `on_startup`, `on_shutdown`, `on_app_init`, `before_request`, `after_request`, `after_response`, `before_send`, `after_exception` | Prefer `lifespan=[...]` async context managers for resources needing teardown. |
| State, Stores & Cache | `state`, `stores`, `response_cache_config`, `cache_control`, `etag` | `stores` accepts `StoreRegistry` or `dict[str, Store]`; stores join lifespan automatically. |
| Serialization & DTOs | `dto`, `return_dto`, `type_encoders`, `type_decoders`, `request_max_body_size`, `multipart_form_part_limit` | `request_max_body_size` defaults to `10_000_000` bytes. |
| OpenAPI & Templates | `openapi_config`, `template_config`, `tags`, `include_in_schema`, `opt`, `parameters` | Pass `openapi_config=None` to disable `/schema`. |
| Events & Debugging | `listeners`, `event_emitter_backend`, `logging_config`, `exception_handlers`, `debug`, `pdb_on_exception`, `debugger_module` | `event_emitter_backend` defaults to `SimpleEventEmitter`. |

```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from litestar import Litestar, Request, get
from litestar.config.app import AppConfig
from litestar.datastructures import ImmutableState, State
from litestar.events import listener
from litestar.static_files import create_static_files_router


@asynccontextmanager
async def db_lifespan(app: Litestar) -> AsyncIterator[None]:
    app.state.ready = True
    try:
        yield
    finally:
        app.state.ready = False


def normalize_app_config(app_config: AppConfig) -> AppConfig:
    app_config.tags.append("v1")
    return app_config


@listener("audit.event")
async def handle_audit_event(event_name: str, actor_id: str) -> None:
    _ = (event_name, actor_id)


@get("/health")
async def health_check(
    state: ImmutableState,
    request: Request[object, object, State],
) -> dict[str, bool]:
    request.app.emit("audit.event", event_name="health_check", actor_id="system")
    return {"ready": bool(state.get("ready", False))}


def create_app() -> Litestar:
    return Litestar(
        route_handlers=[
            health_check,
            create_static_files_router(path="/static", directories=["public"]),
        ],
        path="/api",
        lifespan=[db_lifespan],
        on_app_init=[normalize_app_config],
        listeners=[handle_audit_event],
        state=State({"ready": False}),
    )
```

## `ApplicationCore` + `create_app()`

For multi-domain apps, encapsulate `AppConfig` and CLI wiring in `ApplicationCore(InitPlugin, CLIPlugin)` so `create_app() -> Litestar` stays a single plugin registration. Use direct `Litestar(...)` kwargs for small services or tests.

```python
import click
from litestar import Litestar
from litestar.config.app import AppConfig
from litestar.config.response_cache import ResponseCacheConfig
from litestar.logging import LoggingConfig
from litestar.plugins import CLIPlugin, InitPlugin
from litestar.stores.memory import MemoryStore
from litestar.stores.registry import StoreRegistry


class ApplicationCore(InitPlugin, CLIPlugin):
    """Centralize app and CLI initialization."""

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        app_config.stores = StoreRegistry(stores={"response_cache": MemoryStore()})
        app_config.response_cache_config = ResponseCacheConfig(default_expiration=60)
        app_config.logging_config = LoggingConfig(log_exceptions="always", disable_stack_trace={404})
        return app_config

    def on_cli_init(self, cli: click.Group) -> None:
        _ = cli


def create_app() -> Litestar:
    return Litestar(plugins=[ApplicationCore()])
```

## Lifecycle Execution Order

| Hook | Runs |
| --- | --- |
| `on_app_init` | Sync boot before routes/middleware finalize (`InitPlugin.on_app_init` runs before `Litestar(on_app_init=[...])`). |
| `CLIPlugin.server_lifespan` | Sync context manager wrapping the `litestar run` server process before workers fork. |
| `lifespan` | ASGI startup/shutdown async context managers in registration order. |
| `on_startup` / `on_shutdown` | Before serving requests / after draining requests. |
| `before_request` | Before handler; returning a value/response short-circuits the handler. |
| `after_request` | After handler builds `Response`, before ASGI send. |
| `before_send` | Low-level hook invoked on every ASGI send message. |
| `after_response` | After HTTP response has been sent. |
| `after_exception` | On exception, before `exception_handlers` map it to a response. |

## `State` and `ImmutableState`

`State` (`from litestar.datastructures import State, ImmutableState`) is a thread-safe (`RLock`-guarded) mapping supporting both `state.db_pool` and `state["db_pool"]`.

- Pass initial state via `Litestar(state=State({...}))` or populate `app.state` inside `lifespan`.
- Inject `state: ImmutableState` for read-only access and `state: State` only when mutation is needed.
- Helpers: `state.dict()`, `state.copy()`, `state.immutable_copy() -> ImmutableState`, `immutable.mutable_copy() -> State`.

## 2.22–2.25 Explicit Declaration Contracts

Avoid deprecated forms removed in Litestar 3.0:

- **Parameters (2.22)**: use `FromPath[T]`, `FromQuery[T]`, `FromHeader[T]`, `FromCookie[T]`, or `Annotated[T, PathParameter(...)]` / `QueryParameter(...)` / `HeaderParameter(...)` / `CookieParameter(...)` when constraints or `name=` aliases are needed.
- **Bodies (2.23/2.25)**: use `JSONBody[T]`, `RequestBody[T]`, `MsgPackBody[T]`, `MultipartBody[T]`, or `URLEncodedBody[T]` on `data`.
- **Reserved kwargs (2.25)**: annotate `body: RawBody`, `query: QueryParams`, `cookies: RequestCookies`, `headers: Headers`, `scope: Scope` (untyped reserved kwargs emit `LitestarDeprecationWarning`).
- **Dependencies (2.23/2.24)**: use `NamedDependency[T]` (`litestar.di`) and `SkipValidation[T]` (`litestar.params`); `litestar.params.Dependency` and implicit name-matched dependencies are deprecated.
- **Imports & OpenAPI (2.22–2.24)**: import from `litestar.plugins.*` (not `litestar.contrib.*`) and `advanced_alchemy` (not `litestar.repository`). `Decimal` emits `type: "string"` in OpenAPI. Nullable fields (`T | None`) without `= None` stay `required` in OpenAPI 3.1. Malformed `Host` headers return `400`.
