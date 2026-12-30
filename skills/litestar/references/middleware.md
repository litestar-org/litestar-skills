# Middleware Execution Order, `ASGIMiddleware`, and Built-in Configs

Contents:

- [Execution Order](#execution-order)
- [Custom Middleware (`ASGIMiddleware` vs `DefineMiddleware`)](#custom-middleware-asgimiddleware-vs-definemiddleware)
- [App-Level Middleware Configs](#app-level-middleware-configs)
- [`.middleware` Property Configs](#middleware-property-configs)

## Execution Order

1. **Pre-routing (outer ASGI boundary)**: `OpenTelemetryPlugin` -> `CORSMiddleware` -> outer `ExceptionHandlerMiddleware` (routing `404`/`405` and CORS errors) -> `ASGIRouter` (populates `scope["route_handler"]`, `scope["path_params"]`).
2. **Per-route stack (outermost to innermost)**: user `middleware=[...]` (`app -> router -> controller -> handler`) -> `AllowedHostsMiddleware` -> `ResponseCacheMiddleware` -> `CompressionMiddleware` -> `CSRFMiddleware` -> inner `ExceptionHandlerMiddleware` -> `guards` -> `before_request` -> deps & handler -> `after_request` -> `after_response`.

## Custom Middleware (`ASGIMiddleware` vs `DefineMiddleware`)

Subclass `ASGIMiddleware` (`litestar.middleware.ASGIMiddleware`) for custom middleware (`AbstractMiddleware` is deprecated since 2.15). Instances are reused across requests, so never store per-request mutable state on `self` — use `scope["state"]` or `ContextVar`.

- `scopes`: `tuple[ScopeType, ...]` (defaults to HTTP, WS, ASGI).
- `exclude_path_pattern`: anchored regex(es) checked against static `route_handler.paths` (in 3.0 checked only at build time; 2.24–2.25 warns when static and runtime checks diverge).
- `should_bypass_for_scope`: runtime predicate `Callable[[Scope], bool]` for dynamic path/header/extension checks.
- `exclude_opt_key`: truthy `route_handler.opt` key that bypasses the middleware.

```python
import time
from uuid import uuid4

from litestar import Litestar, get
from litestar.datastructures import MutableScopeHeaders
from litestar.enums import ScopeType
from litestar.middleware import ASGIMiddleware
from litestar.types import ASGIApp, Message, Receive, Scope, Send


def bypass_assets(scope: Scope) -> bool:
    return scope.get("path", "").endswith((".css", ".js", ".png", ".ico"))


class RequestTimingMiddleware(ASGIMiddleware):
    scopes = (ScopeType.HTTP,)
    exclude_path_pattern = ("^/health$", "^/metrics$", "^/schema")
    exclude_opt_key = "skip_timing"
    should_bypass_for_scope = staticmethod(bypass_assets)

    async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
        start = time.perf_counter()
        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableScopeHeaders.from_message(message=message)
                headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - start) * 1000:.2f}"
                headers["X-Request-ID"] = request_id
            await send(message)

        await next_app(scope, receive, send_wrapper)


@get("/health", opt={"skip_timing": True})
async def health() -> dict[str, str]:
    return {"status": "ok"}


app = Litestar(route_handlers=[health], middleware=[RequestTimingMiddleware()])
```

Use `DefineMiddleware(cls, *args, **kwargs)` only for `AbstractAuthenticationMiddleware` subclasses, `MiddlewareProtocol` classes (`__init__(self, app: ASGIApp, ...)`), or third-party ASGI middleware.

## App-Level Middleware Configs

Pass these directly to `Litestar(...)`:

| Config | Key Options & Gotchas |
| --- | --- |
| `CORSConfig` (`litestar.config.cors`) | `allow_origins=["*"]`, `allow_methods=["*"]`, `allow_headers=["*"]`, `allow_credentials=False`, `allow_origin_regex`, `expose_headers`, `max_age=600`. |
| `CSRFConfig` (`litestar.config.csrf`) | `secret`, `cookie_name="csrftoken"`, `header_name="x-csrftoken"`, `cookie_secure`, `cookie_httponly`, `cookie_samesite="lax"`, `safe_methods`, `exclude`, **`exclude_from_csrf_key="exclude_from_csrf"`** (not `exclude_opt_key`). Checks header or `_csrf_token` form field. |
| `AllowedHostsConfig` (`litestar.config.allowed_hosts`) | `allowed_hosts` (wildcards must be `"*"` or `"*."`), `exclude`, `exclude_opt_key`, `scopes`, `www_redirect=True`. |
| `CompressionConfig` (`litestar.config.compression`) | `backend="gzip" \| "brotli"` (`litestar[brotli]`), `minimum_size=500`, `gzip_compress_level=9`, `brotli_quality=5`, `brotli_gzip_fallback=True`, `exclude`, `exclude_opt_key`. |
| `ResponseCacheConfig` (`litestar.config.response_cache`) | `default_expiration=60`, `key_builder=default_cache_key_builder`, `store="response_cache"`, `cache_response_filter`. Routes opt in with `cache=True \| seconds \| CACHE_FOREVER`. |

```python
import os

from litestar import Litestar
from litestar.config.allowed_hosts import AllowedHostsConfig
from litestar.config.compression import CompressionConfig
from litestar.config.cors import CORSConfig
from litestar.config.csrf import CSRFConfig

app = Litestar(
    route_handlers=[],
    cors_config=CORSConfig(allow_origins=["https://app.example.com"], allow_credentials=True),
    csrf_config=CSRFConfig(secret=os.environ.get("CSRF_SECRET", "change-me"), cookie_secure=True),
    allowed_hosts=AllowedHostsConfig(allowed_hosts=["example.com", "*.example.com"]),
    compression_config=CompressionConfig(backend="gzip", minimum_size=500),
)
```

## `.middleware` Property Configs

Pass `<config>.middleware` inside `middleware=[...]`:

| Config | Key Options & Gotchas |
| --- | --- |
| `RateLimitConfig` (`litestar.middleware.rate_limit`) | `rate_limit=("minute", 100)` (`second`/`minute`/`hour`/`day`), `store="rate_limit"`, `identifier_for_request`, `set_rate_limit_headers=True`, `exclude`, `exclude_opt_key`. Default `get_remote_address` reads `request.client.host`, not `X-Forwarded-For`; configure proxy headers in Granian/Uvicorn or supply `identifier_for_request`. |
| `LoggingMiddlewareConfig` (`litestar.middleware.logging`) | `request_log_fields`, `response_log_fields`, `request_headers_to_obfuscate`, `request_cookies_to_obfuscate`, `exclude`, `exclude_opt_key`. |
| `ServerSideSessionConfig` (`litestar.middleware.session.server_side`) | `store="sessions"`, `session_id_bytes=32`, `renew_on_access=True`, `key="session"`, `max_age`, `secure`, `httponly`, `samesite`, `scopes`, `exclude`, `exclude_opt_key`. |
| `CookieBackendConfig` (`litestar.middleware.session.client_side`) | `secret` (16, 24, or 32 bytes AES-GCM key), `key="session"`, `max_age`, `secure`, `httponly`, `samesite`, `scopes`. |

```python
from litestar import Litestar, Request
from litestar.middleware.logging import LoggingMiddlewareConfig
from litestar.middleware.rate_limit import RateLimitConfig
from litestar.middleware.session.server_side import ServerSideSessionConfig
from litestar.stores.memory import MemoryStore


async def client_key(request: Request) -> str:
    host = request.client.host if request.client else "anonymous"
    return f"ip:{host}:{request.scope['path']}"


rate_limit = RateLimitConfig(
    rate_limit=("minute", 100),
    identifier_for_request=client_key,
    exclude=["^/health$", "^/schema"],
)
logging_mw = LoggingMiddlewareConfig(request_headers_to_obfuscate={"Authorization", "X-API-KEY"})
sessions = ServerSideSessionConfig(store="sessions", secure=True, httponly=True, samesite="lax")

app = Litestar(
    route_handlers=[],
    middleware=[rate_limit.middleware, logging_mw.middleware, sessions.middleware],
    stores={"rate_limit": MemoryStore(), "sessions": MemoryStore()},
)
```

For `SessionAuth` and custom `AbstractAuthenticationMiddleware`, see [auth-and-guards.md](auth-and-guards.md). For stores and response cache key builders, see [stores-and-caching.md](stores-and-caching.md).
