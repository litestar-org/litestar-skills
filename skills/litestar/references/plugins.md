# Plugins (`litestar.plugins`, Built-ins, and Ordering)

Contents:

- [Plugin Bases and `PluginRegistry`](#plugin-bases-and-pluginregistry)
- [Authoring Custom Plugins](#authoring-custom-plugins)
- [Built-in Plugins](#built-in-plugins)
- [Ecosystem Plugins and Ordering](#ecosystem-plugins-and-ordering)
- [PEP 562 Lazy `plugins.py`](#pep-562-lazy-pluginspy)

## Plugin Bases and `PluginRegistry`

Import from `litestar.plugins`: `InitPlugin`, `CLIPlugin`, `SerializationPlugin`, `OpenAPISchemaPlugin`, `ReceiveRoutePlugin`, `DIPlugin`. Avoid deprecated `*PluginProtocol` variants (e.g., `InitPluginProtocol`, `SerializationPluginProtocol`).

| Base Class | Hooks | Runs |
| --- | --- | --- |
| `InitPlugin` | `on_app_init(self, app_config: AppConfig) -> AppConfig` | During `Litestar.__init__`, before routes/OpenAPI finalize. |
| `CLIPlugin` | `on_cli_init(self, cli: Group)` and `@contextmanager def server_lifespan(self, app: Litestar)` | CLI group init and around `litestar run`. |
| `SerializationPlugin` | `supports_type(field_definition)` / `create_dto_for_type(field_definition)` | DTO resolution for request/response annotations. |
| `OpenAPISchemaPlugin` | `is_plugin_supported_field(field_definition)` / `to_openapi_schema(field_definition, schema_creator)` | OpenAPI schema generation. |
| `ReceiveRoutePlugin` | `receive_route(self, route: BaseRoute) -> None` | Each time an HTTP, WS, or ASGI route is registered. |
| `DIPlugin` | `has_typed_init(type_)` / `get_typed_init(type_) -> tuple[Signature, dict[str, Any]]` | Inspecting custom constructors without standard `__init__` hints. |

At runtime, use `app.plugins.get(MyPlugin)` or `app.plugins.get("MyPlugin")` (not deprecated `app.get_plugin`). `PluginRegistry` also exposes `.init`, `.cli`, `.serialization`, `.openapi`, `.receive_route`, and `.di` tuples.

## Authoring Custom Plugins

```python
from __future__ import annotations

from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from click import Group, command, echo
from litestar import Litestar
from litestar.di import Provide
from litestar.plugins import CLIPlugin, InitPlugin, ReceiveRoutePlugin

if TYPE_CHECKING:
    from litestar.config.app import AppConfig
    from litestar.routes import BaseRoute


@dataclass
class FeatureConfig:
    enabled: bool = True


class FeaturePlugin(InitPlugin, CLIPlugin):
    """Combine AppConfig mutation, lifespan, and CLI subcommands."""

    def __init__(self, config: FeatureConfig | None = None) -> None:
        self.config = config or FeatureConfig()

    @asynccontextmanager
    async def _lifespan(self, app: Litestar) -> AsyncGenerator[None, None]:
        app.state["feature_ready"] = True
        try:
            yield
        finally:
            app.state["feature_ready"] = False

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        if not self.config.enabled:
            return app_config
        app_config.dependencies["feature_plugin"] = Provide(lambda: self, sync_to_thread=False)
        app_config.signature_types.append(FeaturePlugin)
        app_config.lifespan.append(self._lifespan)
        return app_config

    def on_cli_init(self, cli: Group) -> None:
        @command(name="feature-status")
        def feature_status() -> None:
            echo(f"enabled={self.config.enabled}")

        cli.add_command(feature_status)

    @contextmanager
    def server_lifespan(self, app: Litestar) -> Iterator[None]:
        _ = app
        yield


class RouteAuditPlugin(ReceiveRoutePlugin):
    """Collect registered route paths at startup."""

    def __init__(self) -> None:
        self.paths: list[str] = []

    def receive_route(self, route: BaseRoute) -> None:
        self.paths.append(route.path)
```

Prefer subclassing `OpenAPISchemaPlugin` over `OpenAPISchemaPluginProtocol` because it implements `is_plugin_supported_field`.

## Built-in Plugins

- **`PydanticPlugin`** (`litestar.plugins.pydantic`): auto-registered when `pydantic` is installed; pass explicitly to configure `prefer_alias`, `validate_strict`, `round_trip`, `exclude_none`, `exclude_unset`, `exclude_defaults`.
- **`StructlogPlugin`** (`litestar.plugins.structlog`): wraps `StructLoggingConfig` and `LoggingMiddlewareConfig` (`enable_middleware_logging=True`). See [logging-and-observability.md](logging-and-observability.md).
- **`ProblemDetailsPlugin`** (`litestar.plugins.problem_details`): RFC 9457 `application/problem+json` responses. See [exceptions.md](exceptions.md).
- **`FlashPlugin`** (`litestar.plugins.flash`): session-backed flash messages (`flash`, `get_flashes`, `FlashConfig`). Requires `ServerSideSessionConfig`, `CookieBackendConfig`, or `SessionAuth` already in `app_config.middleware` or raises `ImproperlyConfiguredException`.
- **`OpenTelemetryPlugin`** (`litestar.plugins.opentelemetry`): `litestar[opentelemetry]` tracing/metrics.
- **Prometheus (`litestar.plugins.prometheus`)**: exports `PrometheusConfig`, `PrometheusController`, and `PrometheusMiddleware` — **no `PrometheusPlugin` class exists**. Wire `PrometheusController` into `route_handlers` and `prometheus_config.middleware` into `middleware`.
- **`AttrsSchemaPlugin`** (`litestar.plugins.attrs`): OpenAPI schemas for `attrs` classes.
- **`SQLAlchemyPlugin`**: always import `SQLAlchemyPlugin`, `SQLAlchemyAsyncConfig`, `SQLAlchemySyncConfig`, and `SQLAlchemyDTO` from `advanced_alchemy.extensions.litestar` (`litestar.plugins.sqlalchemy` is deprecated since 2.18).

```python
from pathlib import Path

from litestar import Litestar, Request, post
from litestar.middleware.session.server_side import ServerSideSessionConfig
from litestar.plugins.flash import FlashConfig, FlashPlugin, flash
from litestar.plugins.jinja import JinjaTemplateEngine
from litestar.plugins.pydantic import PydanticPlugin
from litestar.response import Redirect
from litestar.template import TemplateConfig

template_config = TemplateConfig(directory=Path("templates"), engine=JinjaTemplateEngine)


@post("/items")
async def create_item(request: Request) -> Redirect:
    flash(request, message="Item created.", category="success")
    return Redirect(path="/items")


app = Litestar(
    route_handlers=[create_item],
    middleware=[ServerSideSessionConfig().middleware],
    template_config=template_config,
    plugins=[
        PydanticPlugin(prefer_alias=True, validate_strict=False),
        FlashPlugin(config=FlashConfig(template_config=template_config)),
    ],
)
```

## Ecosystem Plugins and Ordering

First-party sibling plugins (see sibling skills by name): `litestar-granian` (`GranianPlugin`), `litestar-saq` (`SAQPlugin`), `litestar-queues` (`QueuePlugin`), `litestar-vite` (`VitePlugin`), `litestar-mcp` (`LitestarMCP`), `litestar-email` (`EmailPlugin`), `litestar-security` (`SecurityPlugin`), `litestar-htmx` (`HTMXPlugin`), `litestar-autowire` (`AutowirePlugin`), `advanced-alchemy` (`SQLAlchemyPlugin`), `sqlspec` (`SQLSpecPlugin`).

Plugin `on_app_init` hooks run in list order:

1. **Runtime, logging, and data plugins first**: `GranianPlugin`, `StructlogPlugin`, `SQLAlchemyPlugin` / `SQLSpecPlugin`, `EmailPlugin`.
2. **Route-emitting plugins next**: `SAQPlugin` / `QueuePlugin`, `AsyncAPIPlugin`, `VitePlugin`, `LitestarMCP`, `AutowirePlugin`.
3. **`ProblemDetailsPlugin` after `VitePlugin`**: explicitly map both `HTTPException` and `NotFoundException` in `exception_to_problem_detail_map` so SPA/Inertia handlers do not override Problem Details API responses.
4. **`SecurityPlugin` strictly last**: ensures route compilation sees every route emitted by other plugins.

```python
from litestar.exceptions import HTTPException, NotFoundException
from litestar.plugins.problem_details import (
    ProblemDetailsConfig,
    ProblemDetailsException,
    ProblemDetailsPlugin,
)


def http_exc_to_problem(exc: HTTPException) -> ProblemDetailsException:
    return ProblemDetailsException(
        status_code=exc.status_code,
        title=exc.detail,
        detail=exc.detail,
        extra=exc.extra,
        headers=exc.headers,
    )


problem_details = ProblemDetailsPlugin(
    config=ProblemDetailsConfig(
        enable_for_all_http_exceptions=True,
        exception_to_problem_detail_map={
            HTTPException: http_exc_to_problem,
            NotFoundException: http_exc_to_problem,
        },
    )
)
```

## PEP 562 Lazy `plugins.py`

Defer plugin construction via `@cache` + `__getattr__` and provide `_reset()` so tests can monkeypatch env vars before plugins instantiate:

```python
from functools import cache
from typing import Any

from litestar.channels import ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend


@cache
def get_channels() -> ChannelsPlugin:
    return ChannelsPlugin(backend=MemoryChannelsBackend(history=60), arbitrary_channels_allowed=True)


def _reset() -> None:
    get_channels.cache_clear()


def __getattr__(name: str) -> Any:
    if name == "channels":
        return get_channels()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
```

See [exceptions.md](exceptions.md), [channels-and-sse.md](channels-and-sse.md), and [settings.md](settings.md).
