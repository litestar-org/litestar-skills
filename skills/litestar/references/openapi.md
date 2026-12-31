# OpenAPI Configuration, Render Plugins, and Security

Contents:

- [`OpenAPIConfig` Options](#openapiconfig-options)
- [Render Plugins](#render-plugins)
- [Route Metadata, `ResponseSpec`, and `Operation`](#route-metadata-responsespec-and-operation)
- [Parameter and Body Schema Hooks](#parameter-and-body-schema-hooks)
- [Security Schemes](#security-schemes)

## `OpenAPIConfig` Options

Import `OpenAPIConfig` from `litestar.openapi`. Passing a non-`None` config to `Litestar(openapi_config=...)` enables `OpenAPIPlugin` automatically.

| Option | Default | Purpose |
| --- | --- | --- |
| `title` / `version` | required | OpenAPI `info` title and version. |
| `path` | `"/schema"` | Base URL path (ignored if `openapi_router` is set). |
| `render_plugins` | `()` | UI/spec plugins; omitting mounts legacy defaults (ReDoc root, Swagger, RapiDoc, Stoplight, JSON, YAML). Pass `[ScalarRenderPlugin(path="/")]` explicitly for Scalar. |
| `openapi_router` | `None` | Custom `Router` for docs (attach `guards`, `middleware`, or custom `path`). |
| `create_examples` / `random_seed` | `False` / `10` | Deterministic Polyfactory example generation. |
| `use_handler_docstrings` | `False` | Use docstrings as operation `description` when decorator omits it. |
| `operation_id_creator` | `default_operation_id_creator` | Custom `operationId` builder. |
| `components` | `Components()` | Reusable `schemas`, `security_schemes`, `headers`, `parameters`, `responses`, `examples` (lists merge). |
| `security` | `None` | Global `list[dict[str, list[str]]]` requirements. |
| `servers`, `tags`, `webhooks` | `[Server(url="/")]`, `None`, `None` | Server list, tag metadata, OpenAPI 3.1 webhooks. |

Avoid deprecated `openapi_controller`, `root_schema_site`, `enabled_endpoints`, and `OpenAPIController` (removed in 3.0); use `render_plugins`, `path`, and `openapi_router`.

## Render Plugins

All live in `litestar.openapi.plugins`:

| Plugin | Default Path | Key Options |
| --- | --- | --- |
| `ScalarRenderPlugin` | `"/scalar"` | `version="latest"`, `js_url`, `css_url`, `path`, `options` |
| `SwaggerRenderPlugin` | `"/swagger"` | `version="5.18.2"`, `init_oauth`, `oauth2_redirect_url`, `path` (registers `/oauth2-redirect.html`) |
| `RedocRenderPlugin` | `"/redoc"` | `version="latest"`, `google_fonts=True` (`False` for air-gapped), `path` |
| `RapidocRenderPlugin` | `"/rapidoc"` | `version="9.3.4"`, `js_url`, `path` |
| `StoplightRenderPlugin` | `"/elements"` | `version="7.7.18"`, `js_url`, `css_url`, `path` |
| `JsonRenderPlugin` | `"/openapi.json"` | Auto-added if no plugin serves `"/openapi.json"` |
| `YamlRenderPlugin` | `("/openapi.yaml", "/openapi.yml")` | Serves YAML specs at both extensions |

Swagger and RapiDoc auto-inject a CSRF header interceptor when `app.csrf_config` has `cookie_httponly=False`. When `render_plugins` is non-empty, root (`/schema`) serves the first plugin with `path="/"` or falls back to `render_plugins[0]`.

```python
from litestar import Litestar, Router
from litestar.openapi import OpenAPIConfig
from litestar.openapi.plugins import ScalarRenderPlugin, SwaggerRenderPlugin, YamlRenderPlugin

docs_router = Router(path="/docs", include_in_schema=False)

app = Litestar(
    route_handlers=[],
    openapi_config=OpenAPIConfig(
        title="Platform API",
        version="2025.1",
        openapi_router=docs_router,
        use_handler_docstrings=True,
        render_plugins=[ScalarRenderPlugin(path="/"), SwaggerRenderPlugin(path="/swagger"), YamlRenderPlugin()],
    ),
)
```

## Route Metadata, `ResponseSpec`, and `Operation`

HTTP decorators accept `tags`, `summary`, `description`, `operation_id`, `operation_class`, `deprecated`, `include_in_schema`, `raises`, `response_description`, `responses`, and `security`.

```python
import msgspec
from litestar import get
from litestar.exceptions import NotAuthorizedException, NotFoundException
from litestar.openapi import ResponseSpec
from litestar.openapi.spec import Example
from litestar.params import FromPath


class ProblemBody(msgspec.Struct):
    detail: str
    status_code: int


@get(
    "/invoices/{invoice_id:str}",
    tags=["Invoices"],
    raises=[NotAuthorizedException, NotFoundException],
    responses={
        409: ResponseSpec(
            data_container=ProblemBody,
            description="Invoice is locked",
            generate_examples=False,
            examples=[Example(summary="Locked", value={"detail": "locked", "status_code": 409})],
        ),
        204: ResponseSpec(data_container=None, description="No content"),
    },
)
async def get_invoice(invoice_id: FromPath[str]) -> dict[str, str]:
    """Return an invoice by ID."""
    return {"id": invoice_id}
```

Pass `data_container=None` for bodyless statuses (`204`, `304`).

## Parameter and Body Schema Hooks

`*Parameter` and `Body` accept `title`, `description`, `examples`, `schema_extra` (merged into `Schema`; unknown keys go to `Schema.extra`), `schema_component_key`, and (on `*Parameter`) `include_in_schema=False` to hide internal headers/params while still parsing them.

In Litestar 2.25, when a parameter schema wraps a component `$ref` inside `allOf` (such as an `Enum`) without its own `description`, OpenAPI inherits `description` from the referenced schema in `SchemaRegistry`.

## Security Schemes

`JWTAuth`, `JWTCookieAuth`, and `SessionAuth` register schemes automatically; define custom schemes via `Components(security_schemes=...)`:

```python
from litestar import Litestar, get
from litestar.openapi import OpenAPIConfig
from litestar.openapi.spec import Components, OAuthFlow, OAuthFlows, SecurityScheme

openapi_config = OpenAPIConfig(
    title="Secure API",
    version="1.0.0",
    components=Components(
        security_schemes={
            "BearerAuth": SecurityScheme(type="http", scheme="bearer", bearer_format="JWT"),
            "ApiKeyHeader": SecurityScheme(type="apiKey", name="X-API-Key", security_scheme_in="header"),
            "OAuth2Auth": SecurityScheme(
                type="oauth2",
                flows=OAuthFlows(
                    authorization_code=OAuthFlow(
                        authorization_url="https://auth.example.com/oauth/authorize",
                        token_url="https://auth.example.com/oauth/token",
                        scopes={"read:items": "Read items"},
                    )
                ),
            ),
        }
    ),
    security=[{"BearerAuth": []}],
)


@get("/public-ping", security=[])
async def public_ping() -> dict[str, bool]:
    return {"ok": True}


app = Litestar(route_handlers=[public_ping], openapi_config=openapi_config)
```

See [dtos.md](dtos.md) and [parameters.md](parameters.md).
