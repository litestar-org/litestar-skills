# Composition Reference

Contents:

- [Plugin Ordering and Exclusions](#plugin-ordering-and-exclusions)
- [Compiler Checks and Plugin Patterns](#compiler-checks-and-plugin-patterns)
- [Inspecting Route Posture](#inspecting-route-posture)
- [Machine-Only Plugin Surfaces](#machine-only-plugin-surfaces)
- [Well-Known Metadata Routes](#well-known-metadata-routes)

## Plugin Ordering and Exclusions

With mechanisms configured, any route without an explicit policy compiles to implicit `required()`.

- **Register `SecurityPlugin` last** in `Litestar(plugins=[...])` so its compiler sees routes registered by `QueuePlugin`, `AsyncAPIPlugin`, `VitePlugin`, `LitestarMCP`, and `AutowirePlugin`.
- **Session middleware detection:** `SecurityPlugin` and `OwnedSessionBackend` recognize both `DefineMiddleware`-wrapped and bare `ASGIMiddleware` `SessionMiddleware` instances.
- **`exclude_from_auth` opt** (configurable via `SecurityConfig.exclude_opt_key`) applies across handler, controller, router, and app layers with innermost owner winning. Setting both `auth` and truthy `exclude_from_auth` on the same layer fails startup.
- For third-party plugin routers whose `opt` you do not control, use anchored regexes in `SecurityConfig(exclude=[...])`:

```python
from litestar import Litestar
from litestar.static_files import create_static_files_router
from litestar_security import SecurityConfig, SecurityPlugin

app = Litestar(
    route_handlers=[
        api_router,
        create_static_files_router(path="/static", directories=["public"]),
    ],
    plugins=[SecurityPlugin(SecurityConfig(exclude=["^/static", "^/assets"]))],
)
```

Exclusions apply at route compilation so OpenAPI matches runtime behavior. Anchor every pattern with `^` to keep exclusions narrow.

## Compiler Checks and Plugin Patterns

- Patterns match registered route paths from position zero (unlike Litestar's middleware, which searches mid-path).
- A route declaring `auth` (including via app-wide `opt={"auth": ...}`) that also matches `exclude` fails startup. Scope default `opt={"auth": ...}` to your application router, not the `Litestar` app root.
- An unmatched exclusion pattern emits `LitestarWarning` rather than failing.

| Plugin | Pattern |
| --- | --- |
| `litestar-vite` | `"^"` + configured asset URL (e.g. `"^/static"`) |
| `litestar-saq` | `"^"` + configured web path (e.g. `"^/saq"`) |
| `litestar-asyncapi` | `"^"` + configured schema path |
| `debug-toolbar` | `"^"` + configured toolbar path |

Built-in OpenAPI routes (`/schema`, `/docs`) are already marked `public()` by `RouteCompiler._is_openapi_handler`; do not add them to `exclude`. To keep a plugin's dashboard authenticated with a custom policy, wrap its router instead of excluding it:

```python
from litestar import Router
from litestar_security import required

operations = Router(path="/", route_handlers=[queue_router], opt={"auth": required("session")})
```

## Inspecting Route Posture

```bash
LITESTAR_APP=app:app litestar security routes
```

Prints each route's Path, Method, Policy, Auth status, CSRF mode (`native (header-exempt)` only on unsafe methods when `csrf_exempt_header_credentials=True`; `"QUERY"` stays safe), and inherited Guards. Warns if an excluded route still carries guards.

## Machine-Only Plugin Surfaces

Machine surfaces like `/mcp` have no browser cookie. Restricting them to non-session mechanisms (`required("api-key", "google-iap")`) keeps them fail-closed and derives browser CSRF exemption automatically. Pass `route_opt={AUTH_POLICY_OPT_KEY: ...}` on `MCPConfig` (for `PromptController`/`SkillController`, set `opt = {"auth": public()}` without `ClassVar`), or stamp `AUTH_POLICY_OPT_KEY` via an `InitPlugin` placed before `SecurityPlugin`:

```python
from litestar.config.app import AppConfig
from litestar.plugins import InitPlugin
from litestar.router import Router
from litestar.routes import HTTPRoute
from litestar_security.authentication import AUTH_POLICY_OPT_KEY, required


class MCPRoutePolicy(InitPlugin):
    __slots__ = ("base_path", "iap_enabled")

    def __init__(self, *, base_path: str = "/mcp", iap_enabled: bool = False) -> None:
        self.base_path = base_path
        self.iap_enabled = iap_enabled

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        policy = required("api-key", "google-iap") if self.iap_enabled else required("api-key")
        for registered in app_config.route_handlers:
            if not (isinstance(registered, Router) and registered.path == self.base_path):
                continue
            for route in registered.routes:
                if isinstance(route, HTTPRoute):
                    for handler in route.route_handlers:
                        handler.opt[AUTH_POLICY_OPT_KEY] = policy
        return app_config
```

## Well-Known Metadata Routes

`ProtectedResourceConfig` (`/.well-known/oauth-protected-resource`) and `LocalJWKSConfig` (`/auth/.well-known/jwks.json`) register `auth=public()` automatically. Mark custom `/.well-known` routers with `opt={"auth": public()}` and **do not** add `r"^/\.well-known"` to `SecurityConfig.exclude` (matching a `public()` route raises `ImproperlyConfiguredException`; matching nothing emits `LitestarWarning`):

```python
from litestar import Router, get
from litestar_security import public
from litestar_security.providers import ProtectedResourceConfig


@get("/openid-configuration")
async def openid_configuration() -> dict[str, str]:
    return {"issuer": "https://auth.example.com"}


well_known_router = Router(
    path="/.well-known",
    route_handlers=[openid_configuration],
    opt={"auth": public()},
)
protected_resource = ProtectedResourceConfig(
    resource="https://api.example.com",
    authorization_servers=("https://auth.example.com",),
    scopes_supported=("read:orders",),
    register_route=False,
)
```

For general plugin init hook ordering, see the `litestar` skill.
