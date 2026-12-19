---
name: litestar
description: "Use when working with Litestar, Controller, Router, @get/@post, FromPath, MsgspecDTO, OpenAPIConfig, Provide, FromDishka, Guard, ASGIMiddleware, HTTPException, ChannelsPlugin, or WebSocket. Not for standalone libs."
---

# Litestar Core Framework & Ecosystem Hub

Use this skill for core **Litestar 2.25.0** subsystems and to route to standalone Litestar ecosystem skills. Do not copy unreleased `main` APIs into consumer examples.

## Code Style Rules

- Prefer first-party ecosystem packages (`litestar-granian`, `advanced-alchemy`, `sqlspec`, `msgspec`, `litestar-saq`, `litestar-queues`, `litestar-vite`, `litestar-autowire`, `litestar-security`, `litestar-email`, `litestar-mcp`, `litestar-htmx`) and match the project's existing stack.
- Keep `Litestar(...)` wiring thin: group domain routes in `Controller` / `Router` hierarchies and centralize app setup in `create_app() -> Litestar` (or `ApplicationCore(InitPlugin, CLIPlugin)`).
- Use explicit 2.25 parameter, body, reserved-kwarg, and dependency markers (`FromPath`, `FromQuery`, `FromHeader`, `FromCookie`, `JSONBody`, `RequestBody`, `RawBody`, `QueryParams`, `RequestCookies`, `NamedDependency`, `SkipValidation`); avoid untyped reserved kwargs and deprecated `litestar.params.Dependency`.
- Define explicit `msgspec.Struct` (`rename="camel"`) or `dto`/`return_dto` boundary contracts; never expose raw ORM models without field exclusions.
- Enforce auth in middleware or `litestar-security`, authorization in `Guard` functions (never inside handlers), cross-cutting HTTP rules in built-in middleware configs (`CORSConfig`, `CSRFConfig`, `AllowedHostsConfig`, `RateLimitConfig`, `CompressionConfig`), and domain errors via `exception_handlers`.

## Quick Reference

### Core Framework Subsystems (This Skill)

| Subsystem | Key Symbols / Patterns | Reference |
| --- | --- | --- |
| App Composition & Lifecycle | `Litestar`, `AppConfig`, `ApplicationCore`, `lifespan`, `State`, `ImmutableState`, 2.22–2.25 contracts | [app-and-lifecycle.md](references/app-and-lifecycle.md) |
| CLI & Project Config | Autodiscovery, `LITESTAR_*` env vars, `litestar run`/`info`/`routes`/`schema`/`sessions`, `CLIPlugin`, `litestar.toml` | [cli-and-config.md](references/cli-and-config.md) |
| Route Handlers & Controllers | `@get`/`@post`/`@put`/`@patch`/`@delete`, `@asgi(..., copy_scope=True)`, `Controller`, `Router`, layered resolution | [handlers.md](references/handlers.md) |
| Parameters & Request Bodies | `FromPath`, `FromQuery`, `FromHeader`, `FromCookie`, `JSONBody`, `RequestBody`, `MsgPackBody`, `MultipartBody`, `URLEncodedBody`, `RawBody`, `QueryParams`, `RequestCookies`, `UploadFile` | [parameters.md](references/parameters.md) |
| Domain Package Layout | `domains/<name>/` layout, Ruff `banned-api` boundary rules, full-stack slice | [layout.md](references/layout.md) |
| DTOs & Boundary Contracts | `MsgspecDTO`, `SQLAlchemyDTO`, `DataclassDTO`, `PydanticDTO`, `DTOConfig`, `DTOData[T]`, `DTOField`, `Mark` | [dtos.md](references/dtos.md) |
| OpenAPI & Schema UI | `OpenAPIConfig`, render plugins, `ResponseSpec`, `Operation`, `allOf` `$ref` descriptions, security schemes | [openapi.md](references/openapi.md) |
| Dependency Injection & Dishka | `Provide` (factory vs class trap), `NamedDependency[T]`, `SkipValidation[T]`, `FromDishka[T]`, `with_lookup_scope` | [di-and-dishka.md](references/di-and-dishka.md) |
| Authentication & Guards | `Guard` callables, `ASGIConnection`, `JWTAuth`, `JWTCookieAuth`, `SessionAuth`, OAuth2, tenant guards | [auth-and-guards.md](references/auth-and-guards.md) |
| Middleware & HTTP Security | `ASGIMiddleware`, `DefineMiddleware`, `CORSConfig`, `CSRFConfig`, `AllowedHostsConfig`, `CompressionConfig`, `RateLimitConfig` | [middleware.md](references/middleware.md) |
| Exceptions & Problem Details | `HTTPException` hierarchy, `ApplicationError` mapping, `exception_handlers`, `ProblemDetailsConfig` | [exceptions.md](references/exceptions.md) |
| Plugin Protocols & Ordering | `InitPlugin`, `CLIPlugin`, `SerializationPlugin`, `OpenAPISchemaPlugin`, `DIPlugin`, `SecurityPlugin` last, PEP 562 lazy `plugins.py` | [plugins.md](references/plugins.md) |
| WebSockets | `@websocket`, `WebSocket`, `@websocket_listener`, `@websocket_stream`, WS Dishka DI, WS guards, `stream_pubsub` | [websockets.md](references/websockets.md) |
| Channels & Server-Sent Events | `ChannelsPlugin` (`Memory`, `Redis`, `AsyncPg`, `PsycoPg`, `SQLSpec`), `ServerSentEvent`, `Stream` `Content-Type` override, `RealtimePublisher` | [channels-and-sse.md](references/channels-and-sse.md) |
| Typed Settings & Env Config | `dataclass` + `get_env` vs `pydantic-settings`, `@lru_cache` factories, plugin config builders | [settings.md](references/settings.md) |
| Filters & Pagination | `create_filter_dependencies`, `FilterTypes`, `OffsetPagination`, `ClassicPagination`, cursor pagination, search | [filters-and-pagination.md](references/filters-and-pagination.md) |
| Data Services & Repositories | `SQLAlchemyAsyncRepositoryService` (`advanced-alchemy`) and `SQLSpecAsyncService` (`sqlspec`, config-held `provide_session`) | [services-and-repos.md](references/services-and-repos.md) |
| Logging & Observability | `LoggingConfig`, `StructlogPlugin`, `OpenTelemetryPlugin`, `PrometheusConfig`, `PrometheusController` | [logging-and-observability.md](references/logging-and-observability.md) |
| Stores & Response Caching | `StoreRegistry`, `MemoryStore`, `FileStore`, `RedisStore`, `ValkeyStore`, DB `ServerSideSessionConfig`, `ResponseCacheConfig` | [stores-and-caching.md](references/stores-and-caching.md) |

### Standalone Ecosystem Skills

| Task | Skill |
| --- | --- |
| Domain-package discovery (`AutowirePlugin`, `domain_packages`) | [litestar-autowire](../litestar-autowire/SKILL.md) |
| `msgspec.Struct`, `Meta`, tagged unions, JSON/MsgPack encode/decode hooks | [msgspec](../msgspec/SKILL.md) |
| `SecurityPlugin`, `CurrentUser`, `Principal`, `@requires_role`/`@requires_scope`/`@requires_tenant` | [litestar-security](../litestar-security/SKILL.md) |
| SQLAlchemy ORM models, `SQLAlchemyPlugin`, Alembic migrations, repositories | [advanced-alchemy](../advanced-alchemy/SKILL.md) |
| SQL-first drivers, `SQLFileLoader`, query builders, ADK stores, data dictionary | [sqlspec](../sqlspec/SKILL.md) |
| Vite asset pipeline, HMR, TypeGen, SPA/hybrid modes, and Inertia.js | [litestar-vite](../litestar-vite/SKILL.md) |
| Server-rendered HTMX requests, partial templates, `HX-*` response helpers | [litestar-htmx](../litestar-htmx/SKILL.md) |
| Background task queues (`litestar-saq` Redis vs `litestar-queues` SQL/memory) | [litestar-saq](../litestar-saq/SKILL.md), [litestar-queues](../litestar-queues/SKILL.md) |
| Transactional email (`EmailPlugin`) and MCP servers (`LitestarMCP`) | [litestar-email](../litestar-email/SKILL.md), [litestar-mcp](../litestar-mcp/SKILL.md) |
| Granian server, deployment, and PyApp/wheel builds | [litestar-granian](../litestar-granian/SKILL.md), [litestar-deployment](../litestar-deployment/SKILL.md), [litestar-build](../litestar-build/SKILL.md) |
| Testing (`TestClient`, `AsyncTestClient`), factories (`polyfactory`), DB containers (`pytest-databases`) | [litestar-testing](../litestar-testing/SKILL.md), [polyfactory](../polyfactory/SKILL.md), [pytest-databases](../pytest-databases/SKILL.md) |
| Code style, linting, typing, and quality gates | [litestar-styleguide](../litestar-styleguide/SKILL.md) |

<workflow>

## Workflow

1. **Detect the project stack**: inspect `pyproject.toml`, `litestar.toml`, domain packages, DI (`Provide` vs Dishka), data layer (`advanced-alchemy` vs `sqlspec`), settings (`dataclass` vs `pydantic-settings`), and auth (`JWTAuth`/`SessionAuth` vs `litestar-security`).
2. **Open the matching core reference** from the Core Framework Subsystems table above before authoring routes, DI providers, guards, plugins, or streaming endpoints.
3. **Delegate ecosystem packages** to the matching Standalone Ecosystem Skill above (`sqlspec`, `advanced-alchemy`, `litestar-security`, `litestar-autowire`, `litestar-vite`, `litestar-mcp`, `litestar-queues`/`litestar-saq`).
4. **Keep the stack consistent**: never mix two persistence layers, two DI containers, or two settings paradigms unless the repository bridges them intentionally.

</workflow>

<guardrails>

## Guardrails

- Do not infer a new stack from examples — match the current project's data layer, DI pattern, settings style, and auth mechanism first.
- Do not put authentication, authorization, SQL queries, `os.getenv()` calls, or heavy background work directly inside route handlers.
- Do not use deprecated `StaticFilesConfig`, `InitPluginProtocol`/`CLIPluginProtocol` (use `InitPlugin`/`CLIPlugin`), `litestar.contrib.*`, `litestar.repository`, `litestar.params.Dependency`, or implicit dependency parameters.
- Do not pass `Provide(ServiceClass)` directly when `__init__` has optional non-dependency defaults; wrap it in a provider factory so defaults do not leak as HTTP query parameters.
- Do not register `SecurityPlugin` before route-emitting plugins (`QueuePlugin`, `AsyncAPIPlugin`, `VitePlugin`, `LitestarMCP`, `AutowirePlugin`), and include `NotFoundException` in `ProblemDetailsConfig.exception_to_problem_detail_map` when pairing with `VitePlugin`.
- Do not expose ORM models directly in `dto` / `return_dto` without `exclude` / `include` rules, and do not call `start_subscription(..., history=N)` on Channels backends without history (`RedisChannelsPubSubBackend`, `AsyncPgChannelsBackend`, `PsycoPgChannelsBackend`).

</guardrails>

<validation>

## Validation Checkpoint

- [ ] Handlers use explicit 2.25 markers (`FromPath`, `FromQuery`, `JSONBody`/`RequestBody`, `RawBody`, `QueryParams`, `RequestCookies`, `NamedDependency`, `SkipValidation`).
- [ ] Contracts use `msgspec.Struct` or `MsgspecDTO` / `SQLAlchemyDTO` with explicit exclusions and `status_code` declarations.
- [ ] Authorization lives in `Guard` callables or `litestar-security` decorators; domain errors map via `exception_handlers` or `ProblemDetailsPlugin`.
- [ ] Plugins follow canonical order (`SecurityPlugin` last) using `InitPlugin` / `CLIPlugin` and built-in middleware configs.
- [ ] Tests exercise routes through `AsyncTestClient` context managers with official test doubles and `@pytest.mark.parametrize`.

</validation>

<example>

## Example

```python
import click
import msgspec
from litestar import Controller, Litestar, get, post
from litestar.config.app import AppConfig
from litestar.di import NamedDependency, Provide
from litestar.exceptions import NotFoundException
from litestar.params import FromPath, FromQuery, JSONBody
from litestar.plugins import CLIPlugin, InitPlugin
from litestar.status_codes import HTTP_201_CREATED


class CatalogItem(msgspec.Struct, rename="camel"):
    id: int
    sku: str
    name: str


class CreateCatalogItem(msgspec.Struct, rename="camel"):
    sku: str
    name: str


class CatalogService:
    async def fetch_item(self, item_id: int, locale: str) -> CatalogItem:
        if item_id <= 0:
            raise NotFoundException(f"Item {item_id} not found")
        return CatalogItem(id=item_id, sku=f"SKU-{item_id}", name=f"Widget ({locale})")

    async def create_item(self, data: CreateCatalogItem) -> CatalogItem:
        return CatalogItem(id=1, sku=data.sku, name=data.name)


async def provide_catalog_service() -> CatalogService:
    return CatalogService()


class CatalogController(Controller):
    path = "/catalog"
    dependencies = {"catalog_service": Provide(provide_catalog_service)}

    @get("/{item_id:int}")
    async def get_item(
        self,
        item_id: FromPath[int],
        catalog_service: NamedDependency[CatalogService],
        locale: FromQuery[str] = "en",
    ) -> CatalogItem:
        return await catalog_service.fetch_item(item_id=item_id, locale=locale)

    @post("/", status_code=HTTP_201_CREATED)
    async def create_item(
        self,
        data: JSONBody[CreateCatalogItem],
        catalog_service: NamedDependency[CatalogService],
    ) -> CatalogItem:
        return await catalog_service.create_item(data)


class ApplicationCore(InitPlugin, CLIPlugin):
    """See references/app-and-lifecycle.md for full ApplicationCore wiring."""

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        app_config.route_handlers.append(CatalogController)
        return app_config

    def on_cli_init(self, cli: click.Group) -> None:
        _ = cli


def create_app() -> Litestar:
    return Litestar(plugins=[ApplicationCore()])
```

See [app-and-lifecycle.md](references/app-and-lifecycle.md) for full `ApplicationCore` composition with CORS, OpenAPI, stores, response caching, and logging.

</example>

## References Index

All 19 core subsystem references are indexed in the [Core Framework Subsystems](#core-framework-subsystems-this-skill) table above (start with [app-and-lifecycle.md](references/app-and-lifecycle.md), [di-and-dishka.md](references/di-and-dishka.md), and [plugins.md](references/plugins.md)).

## Official References

- <https://docs.litestar.dev/> - Litestar documentation
- <https://docs.litestar.dev/latest/reference/> - Litestar API reference
- <https://docs.litestar.dev/latest/release-notes/changelog.html> - Litestar 2.x changelog
- <https://github.com/litestar-org/litestar/tree/v2.25.0> - Audited Litestar 2.25.0 source
- <https://dishka.readthedocs.io/en/stable/integrations/litestar.html> - Dishka Litestar integration

## Shared Styleguide Baseline

- [General](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
