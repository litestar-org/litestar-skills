# Guards, `ASGIConnection`, and Native Security Backends

Contents:

- [Choosing `litestar-security` vs Native Guards](#choosing-litestar-security-vs-native-guards)
- [`ASGIConnection` Identity and Session API](#asgiconnection-identity-and-session-api)
- [Guard Layering, `opt`, and `exclude_from_auth`](#guard-layering-opt-and-exclude_from_auth)
- [Custom `AbstractAuthenticationMiddleware`](#custom-abstractauthenticationmiddleware)
- [Built-in `JWTAuth`, `JWTCookieAuth`, `OAuth2PasswordBearerAuth`, `SessionAuth`](#built-in-jwtauth-jwtcookieauth-oauth2passwordbearerauth-sessionauth)
- [Tenant and WebSocket Guards](#tenant-and-websocket-guards)

## Choosing `litestar-security` vs Native Guards

Put authentication in middleware or a `litestar.security` backend, and authorization in `Guard` callables `(connection: ASGIConnection, route_handler: BaseRouteHandler) -> None`. Use sibling skill `litestar-security` (`SecurityPlugin`, `SecureController`, `CurrentUser[T]`, RBAC/ABAC/tenant helpers) for declarative route policies; use native `litestar.security` + `Guard` when built-in JWT/cookie/OAuth2/session auth suffices.

## `ASGIConnection` Identity and Session API

`ASGIConnection` is the base class for `Request` and `WebSocket`, so guards work on both HTTP and WS routes:

| Attribute / Method | Scope Key | Behavior |
| --- | --- | --- |
| `connection.user` / `.auth` / `.session` | `"user"` / `"auth"` / `"session"` | Raises `ImproperlyConfiguredException` if missing from `scope`. |
| `connection.scope.get("user")` | `"user"` | Safe lookup returning `None` when auth middleware was skipped. |
| `connection.state` | `"state"` | Per-request `State` shared across middleware, guards, deps, handlers. |
| `connection.set_session(val)` / `clear_session()` | `"session"` | Sets dict or `Empty` (clears store + expires cookie). |
| `connection.get_session_id()` | `"_session_id"` | Server-side session ID (`str \| None`). |
| `connection.route_handler` | `"route_handler"` | Matched handler with merged `.opt`. |

## Guard Layering, `opt`, and `exclude_from_auth`

Guards resolve additively outer-to-inner: `Litestar` (including `JWTAuth(guards=...)`) -> `Router` -> `Controller` -> handler. Route `opt` merges outer-to-inner (inner wins); extra decorator kwargs merge into `opt`.

**Critical trap**: `exclude_from_auth=True` skips `AbstractAuthenticationMiddleware`, **not** `guards`. Because `"user"` is never written to `scope`, any app/controller guard touching `connection.user` raises `500 ImproperlyConfiguredException`. Always check `route_handler.opt.get("exclude_from_auth")` or `connection.scope.get("user")` in shared guards, or scope guards to protected routers only.

```python
from litestar import Controller, get
from litestar.connection import ASGIConnection
from litestar.exceptions import NotAuthorizedException, PermissionDeniedException
from litestar.handlers import BaseRouteHandler


async def requires_role(connection: ASGIConnection, route_handler: BaseRouteHandler) -> None:
    if route_handler.opt.get("exclude_from_auth"):
        return
    user = connection.scope.get("user")
    if user is None:
        raise NotAuthorizedException("Authentication required")
    role = route_handler.opt.get("required_role")
    if role and role not in user.roles:
        raise PermissionDeniedException(f"Missing role: {role}")


class ReportsController(Controller):
    path = "/api/reports"
    guards = [requires_role]
    opt = {"required_role": "viewer"}

    @get("/")
    async def list_reports(self) -> list[str]:
        return ["q1"]

    @get("/export", opt={"required_role": "admin"})
    async def export_reports(self) -> dict[str, str]:
        return {"status": "exported"}

    @get("/public", exclude_from_auth=True)
    async def public_summary(self) -> dict[str, str]:
        return {"summary": "public"}
```

## Custom `AbstractAuthenticationMiddleware`

Subclass `AbstractAuthenticationMiddleware` (`litestar.middleware.authentication`) and wrap with `DefineMiddleware`. Constructor options: `exclude` (regex list), `exclude_from_auth_key="exclude_from_auth"`, `exclude_http_methods=(HttpMethod.OPTIONS,)`, `scopes={ScopeType.HTTP, ScopeType.WEBSOCKET}`.

```python
from uuid import UUID

from litestar import Litestar
from litestar.connection import ASGIConnection
from litestar.enums import HttpMethod, ScopeType
from litestar.exceptions import NotAuthorizedException
from litestar.middleware import DefineMiddleware
from litestar.middleware.authentication import AbstractAuthenticationMiddleware, AuthenticationResult
from litestar.security.jwt import Token


class BearerAuthMiddleware(AbstractAuthenticationMiddleware):
    async def authenticate_request(self, connection: ASGIConnection) -> AuthenticationResult:
        header = connection.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            raise NotAuthorizedException("Missing Bearer token")
        token = Token.decode(
            encoded_token=header.removeprefix("Bearer ").strip(),
            secret=connection.app.state.jwt_secret,
            algorithm="HS256",
        )
        user = await connection.app.state.user_service.get(UUID(token.sub))
        if user is None or not user.is_active:
            raise NotAuthorizedException("Invalid user")
        return AuthenticationResult(user=user, auth=token)


auth_mw = DefineMiddleware(
    BearerAuthMiddleware,
    exclude=["^/health$", "^/schema"],
    exclude_http_methods=[HttpMethod.OPTIONS, HttpMethod.HEAD],
    scopes={ScopeType.HTTP, ScopeType.WEBSOCKET},
)
app = Litestar(route_handlers=[], middleware=[auth_mw])
```

## Built-in `JWTAuth`, `JWTCookieAuth`, `OAuth2PasswordBearerAuth`, `SessionAuth`

Wire via `Litestar(on_app_init=[auth.on_app_init])`. All four share `retrieve_user_handler` (returning `None` fails with `401`), `guards`, `exclude`, `exclude_opt_key="exclude_from_auth"`, `exclude_http_methods=["OPTIONS", "HEAD"]`, `scopes`, `route_handlers`, `dependencies`, and `type_encoders`.

- **`Token`** (`litestar[jwt]`): fields `exp`, `sub`, `iat`, `iss`, `aud`, `jti`, `extras`; methods `Token.decode(...)`, `Token.decode_payload(...)`, `token.encode(secret, algorithm)`.
- **`JWTAuth` / `JWTCookieAuth`**: key options `token_secret`, `algorithm="HS256"`, `auth_header="Authorization"`, `default_token_expiration`, `revoked_token_handler` (returns `True` -> `401`), `accepted_audiences`, `accepted_issuers`, `require_claims`, `verify_expiry=True`, `verify_not_before=True`, `strict_audience=False` (RFC 7519 single-string `aud`), `token_cls`. `JWTCookieAuth` checks header first, then HTTP-only cookie, and sets both on `.login(...)`.
- **`OAuth2PasswordBearerAuth`**: adds `token_url` and `oauth_scopes`; `.login(..., send_token_as_response_body=True)` returns `OAuth2Login`.
- **`SessionAuth`**: wraps `ServerSideSessionConfig` (Redis/Valkey/SQL store) or `CookieBackendConfig` (AES-GCM cookie; `secret` must be 16, 24, or 32 bytes) and installs session + auth middleware in order.

```python
import os
from datetime import timedelta
from typing import Any
from uuid import UUID

import msgspec
from litestar import Litestar, Request, Response, get, post
from litestar.connection import ASGIConnection
from litestar.middleware.session.server_side import ServerSideSessionConfig
from litestar.security.jwt import JWTAuth, Token
from litestar.security.session_auth import SessionAuth
from litestar.stores.memory import MemoryStore


class User(msgspec.Struct):
    id: UUID
    email: str


async def retrieve_user(token: Token, connection: ASGIConnection[Any, Any, Any, Any]) -> User | None:
    _ = connection
    return User(id=UUID(token.sub), email="user@example.com")


jwt_auth = JWTAuth[User, Token](
    retrieve_user_handler=retrieve_user,
    token_secret=os.environ.get("JWT_SECRET", "change-me"),
    default_token_expiration=timedelta(hours=12),
    exclude=["^/login$", "^/health$", "^/schema"],
)


@post("/login", exclude_from_auth=True)
async def login() -> Response[User]:
    user = User(id=UUID(int=1), email="user@example.com")
    return jwt_auth.login(identifier=str(user.id), response_body=user)


@get("/me")
async def get_me(request: Request[User, Token, Any]) -> User:
    return request.user


session_cfg = ServerSideSessionConfig(store="sessions", secure=True, httponly=True, samesite="lax")
session_auth = SessionAuth[User, ServerSideSessionConfig](
    retrieve_user_handler=lambda session, conn: None,
    session_backend_config=session_cfg,
    exclude=["^/health$"],
)

app = Litestar(
    route_handlers=[login, get_me],
    on_app_init=[jwt_auth.on_app_init],
    stores={"sessions": MemoryStore()},
)
```

## Tenant and WebSocket Guards

Verify tenant membership from server-resolved path/user state (never trust client tenant headers).

For WebSockets, `AbstractAuthenticationMiddleware`, `JWTAuth`, `JWTCookieAuth`, and `SessionAuth` all include `ScopeType.WEBSOCKET`. Browser `WebSocket` cannot set custom headers, so prefer `JWTCookieAuth`/`SessionAuth` cookies (or short-lived single-use query tokens); non-browser clients can use `Authorization: Bearer`. Raise `WebSocketException` with close code `4001` (authentication failure) or `4003` (authorization failure):

```python
from litestar.connection import ASGIConnection
from litestar.exceptions import PermissionDeniedException, WebSocketException
from litestar.handlers import BaseRouteHandler


async def requires_workspace_member(connection: ASGIConnection, _: BaseRouteHandler) -> None:
    user = connection.scope.get("user")
    if user is None:
        raise PermissionDeniedException("Authentication required")
    if getattr(user, "is_superuser", False):
        return
    workspace_id = connection.path_params.get("workspace_id")
    if workspace_id is None or not await connection.app.state.member_service.is_member(workspace_id, user.id):
        raise PermissionDeniedException("Not a workspace member")


async def requires_ws_workspace_member(connection: ASGIConnection, _: BaseRouteHandler) -> None:
    user = connection.scope.get("user")
    if user is None:
        raise WebSocketException(code=4001, detail="Unauthorized")
    workspace_id = connection.path_params.get("workspace_id")
    if workspace_id is None or not await connection.app.state.member_service.is_member(workspace_id, user.id):
        raise WebSocketException(code=4003, detail="Forbidden")
```

See [middleware.md](middleware.md), [websockets.md](websockets.md), [channels-and-sse.md](channels-and-sse.md), and [exceptions.md](exceptions.md).
