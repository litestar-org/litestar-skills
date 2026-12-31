# Authentication Reference

Contents:

- [Credential Slots and Policy Helpers](#credential-slots-and-policy-helpers)
- [Ownership Layers and Implicit Defaults](#ownership-layers-and-implicit-defaults)
- [Custom Authentication Mechanisms](#custom-authentication-mechanisms)
- [CSRF Interaction](#csrf-interaction)
- [OpenAPI Projection and Status Codes](#openapi-projection-and-status-codes)

## Credential Slots and Policy Helpers

A credential slot owns a physical transport location (cookie, header, or query parameter). Presented malformed or invalid credentials are **terminal** (never downgraded to absent). When multiple credentials succeed, all must resolve to the same subject, and credential-granted permissions **intersect**.

| Helper | Meaning |
| --- | --- |
| `public(*, issue_csrf_cookie=False)` | No auth; excluded from native CSRF unless `issue_csrf_cookie=True` on a safe HTTP handler |
| `required()` / `required("session")` | Any configured mechanism, or the named mechanism |
| `any_of("session", "api-key")` | At least one named mechanism |
| `all_of("api-key", "service-jwt")` | All named mechanisms, same subject |
| `at_least(2, "session", "api-key", "service-jwt")` | N of M mechanisms |
| `optional(policy)` | Authenticate when present; do not require |
| `exclude()` | Bypass auth; leaves native CSRF middleware untouched |
| `mechanism("oauth", "read:user")` | Named mechanism with requested provider scopes |

All helpers take mechanism names (`str` or `MechanismRequirement`), never authorization predicates.

## Ownership Layers and Implicit Defaults

Nearest owner wins: handler `auth=` -> controller (`SecureController` / `PublicController` or `opt`) -> router `opt` -> application `opt`.

```python
from typing import ClassVar

from litestar import Litestar, Router, get
from litestar_security import (
    AuthenticationPolicy,
    PublicController,
    SecureController,
    SecurityConfig,
    SecurityPlugin,
    required,
)


class SystemController(PublicController):
    path = "/health"

    @get("/")
    async def index(self) -> dict[str, str]:
        return {"status": "ok"}


class AccountController(SecureController):
    path = "/accounts"
    auth: ClassVar[AuthenticationPolicy] = required("session")


api_router = Router(path="/api", route_handlers=[AccountController], opt={"auth": required()})
app = Litestar(route_handlers=[SystemController, api_router], plugins=[SecurityPlugin(SecurityConfig())])
```

Custom class attributes on a plain `Controller` are ignored by Litestar; use `SecureController` / `PublicController`, and reserve `opt = {"auth": ...}` (without `ClassVar` for mypy) for routers or third-party controllers.

| Situation | Effective policy |
| --- | --- |
| Mechanisms configured, no inherited policy | `required()` |
| No mechanisms configured | `public()` |

When `SecurityConfig` registers only non-default mechanisms (`participates_by_default=False`), routes without an explicit policy fail at startup with `ImproperlyConfiguredException`; mark public controllers with `PublicController` or `opt = {"auth": public()}`.

## Custom Authentication Mechanisms

When OpenAPI is enabled, custom `AuthenticationMechanism` instances must specify both `scheme_name` and `security_scheme=SecurityScheme(...)` or startup raises `ImproperlyConfiguredException`. Pass `header_credential=True` when extracting exclusively from explicit request headers (never combine with `session_capable=True` or a cookie scheme).

```python
from litestar.openapi.spec import SecurityScheme
from litestar_security import AuthenticationMechanism, SecurityConfig

custom_mechanism = AuthenticationMechanism(
    authenticator=custom_verifier,
    resolver=custom_identity_resolver,
    scheme_name="CustomHeader",
    security_scheme=SecurityScheme(type="apiKey", name="X-Custom-Token", security_scheme_in="header"),
    session_capable=False,
    header_credential=True,
)
security_config = SecurityConfig(slots=(custom_slot,), mechanisms=(custom_mechanism,))
```

## CSRF Interaction

`auth` policies also compile for WebSocket and raw ASGI handlers (see [websockets.md](websockets.md)). For HTTP browser sessions:

- `auth=public()` (`PublicController`) sets `exclude_from_csrf=True`. Setting `opt={"exclude_from_csrf": False}` under `public()` raises `ImproperlyConfiguredException: Native CSRF exclusions must be exactly True`.
- To protect a public cookie-session `POST` route with native CSRF, subclass `SecureController` with `auth = exclude()` and set `opt={"exclude_from_csrf": False}` on the `POST` handler (or set `opt={"csrf_required": True}` / `CSRF_REQUIRED_OPT_KEY` per HTTP handler under `public()`).

```python
from typing import ClassVar

from litestar import post
from litestar_security import AuthenticationPolicy, SecureController, exclude


class PublicFormController(SecureController):
    path = "/forms"
    auth: ClassVar[AuthenticationPolicy] = exclude()

    @post("/submit", opt={"exclude_from_csrf": False})
    async def submit(self) -> dict[str, bool]:
        return {"ok": True}
```

- `auth=public(issue_csrf_cookie=True)` bootstraps the native CSRF cookie on safe HTTP routes (requires `CSRFConfig`; rejects unsafe HTTP, WebSocket, and ASGI routes unless `csrf_required=False`).
- `SecurityConfig(csrf_exempt_header_credentials=True)` (requires native `CSRFConfig`) exempts unsafe hybrid routes carrying verified `header_credential=True` credentials only when `scope["session"]` is empty, at most one `Cookie` header is sent, and no CSRF, session, chunked-session, cookie-scheme, or `__Host-litestar-security-oauth` cookie is present. `CSRF_INTERNAL_EXCLUDE_KEY` is reserved for runtime CSRF gating.
- `SAFE_HTTP_METHODS` includes `"QUERY"` alongside `"GET"`, `"HEAD"`, and `"OPTIONS"`, so `CSRFConfig` with `"QUERY"` passes startup validation.
- `auth=exclude()` (and `SecurityConfig(exclude=[...])` / `exclude_from_auth=True`) leaves routes to Litestar's native CSRF middleware unless `csrf_required=True` is set.
- Generated `POST /oauth/{provider}/callback` handlers (`form_post`, e.g. Apple) mount with `auth=public()` and `SameSite=None; Secure; HttpOnly` on `__Host-litestar-security-oauth` (see [oauth.md](oauth.md)).
- `exclude_from_csrf=True` is accepted only on non-session-capable policies.

## OpenAPI Projection and Status Codes

`auth` drives OpenAPI security requirements; do not hand-write Litestar's `security=`. Built-in schema/docs endpoints (`/schema`, `/docs`) are automatically marked `public()` by `RouteCompiler._is_openapi_handler` — do not add them to `SecurityConfig.exclude`. App routes under an OpenAPI base path still enforce their own `auth`.

Outcomes: authentication failure `401`, guard denial `403`, verification unavailable (fail closed) `503`.
