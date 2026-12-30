# OAuth 2.1, JSON-RPC Middleware, and Readiness Validation

Contents:

- [Built-In OAuth 2.1](#built-in-oauth-21)
- [Opaque Google and OIDC Token Verification](#opaque-google-and-oidc-token-verification)
- [JSON-RPC Middleware](#json-rpc-middleware)
- [Readiness Validation](#readiness-validation)

## Built-In OAuth 2.1

Install `litestar-mcp[oauth]` (`pyjwt[crypto]>=2.10.1`) for built-in OAuth 2.1 verification, RFC 9728 metadata, and optional upstream OAuth proxy routes (DCR / CIMD / PKCE). When the app already uses `litestar-security`, delegate via `MCPConfig(auth=required(...))` and `ProtectedResourceConfig` instead.

```python
from litestar import Litestar
from litestar_mcp import (
    JWTVerifier,
    LitestarMCP,
    MCPConfig,
    OAuthAuthConfig,
    OAuthMetadataConfig,
)

oauth = OAuthAuthConfig(
    verifier=JWTVerifier(
        issuer="https://idp.example.com",
        audience="https://api.example.com/mcp",
        jwks_uri="https://idp.example.com/.well-known/jwks.json",
    ),
    metadata=OAuthMetadataConfig(
        resource="https://api.example.com/mcp",
        authorization_servers=("https://idp.example.com",),
        scopes_supported=("mcp:read", "mcp:write"),
        required_scopes=("mcp:read",),
    ),
)

app = Litestar(plugins=[LitestarMCP(MCPConfig(name="OAuth MCP", oauth=oauth))])
```

| Surface (`litestar_mcp.mcp.auth`) | Purpose |
| --- | --- |
| `JWTVerifier` | Verifies asymmetric JWTs (`RS256`, `ES256`, `PS256`, `EdDSA`) against `jwks_uri` or `public_key` (`allow_insecure_http=False`, `allow_private_networks=False`) |
| `IntrospectionTokenVerifier` | Verifies opaque bearer tokens via RFC 7662 token introspection |
| `TokenInfoVerifier` | Verifies opaque Google `tokeninfo` or OIDC `userinfo` access tokens (no RFC 7662 required) |
| `StaticTokenVerifier` | Fixed token mapping for unit tests and local development |
| `OAuthMetadataConfig` | Serves RFC 9728 `ProtectedResourceMetadata` on root and scoped `/.well-known/oauth-protected-resource` routes |
| `OAuthProxyConfig` / `OAuthProxyService` | Proxies `github_oauth_provider`, `google_oauth_provider`, and `oidc_provider` with PKCE S256, DCR, CIMD, and redirect allowlists |
| `MCPOAuthMiddleware` | Enforces bearer auth and emits RFC 9728 `WWW-Authenticate` challenges |

Always set explicit `allowed_redirect_uris` or `allowed_redirect_hosts` on `OAuthProxyConfig` in production, and leave `allow_insecure_http=False` and `allow_private_networks=False` outside local loopback tests.

## Opaque Google and OIDC Token Verification

Use `TokenInfoVerifier` when `google_oauth_provider` or an OIDC provider returns opaque access tokens without RFC 7662 introspection. It validates `aud` or `azp`, `exp`, `iss`, and `sub`, with optional verified-email enforcement and bounded caching:

```python
from litestar_mcp import OAuthAuthConfig, TokenInfoVerifier

google_verifier = TokenInfoVerifier(
    audience="1234567890-app.apps.googleusercontent.com",
    require_verified_email=True,
    cache_ttl_seconds=60.0,
    cache_max_entries=1024,
)

oidc_userinfo_verifier = TokenInfoVerifier(
    url="https://idp.example.com/userinfo",
    use_bearer_header=True,
    issuer="https://idp.example.com",
    audience="orders-mcp",
    cache_ttl_seconds=60.0,
)
```

- Pass your OAuth client ID as `audience` for Google `tokeninfo` (the default `url="https://oauth2.googleapis.com/tokeninfo"`).
- Most OIDC `userinfo` endpoints omit which client a token was issued to; pass `audience=None` only if tokens issued to any client of that provider are acceptable.

## JSON-RPC Middleware

Attach `MCPMiddleware` instances via `MCPConfig(middleware=[...])` (or `JSONRPCRouter(middleware=...)`). Middleware wraps every JSON-RPC dispatch in order:

```python
from litestar_mcp import (
    ErrorHandlingMiddleware,
    LitestarMCP,
    LoggingMiddleware,
    MCPConfig,
    RateLimitingMiddleware,
    ResponseCachingMiddleware,
    RetryMiddleware,
    TelemetryMiddleware,
    TimingMiddleware,
)

mcp_plugin = LitestarMCP(
    MCPConfig(
        name="Observed MCP",
        middleware=[
            ErrorHandlingMiddleware(),
            TimingMiddleware(),
            LoggingMiddleware(),
            RateLimitingMiddleware(),
            ResponseCachingMiddleware(),
            RetryMiddleware(),
            TelemetryMiddleware(),
        ],
    )
)
```

| Middleware | Responsibility |
| --- | --- |
| `ErrorHandlingMiddleware` | Maps unhandled exceptions to structured JSON-RPC errors without leaking tracebacks |
| `LoggingMiddleware` | Emits structured method, latency, and status logs |
| `TimingMiddleware` | Measures per-request dispatch duration |
| `RateLimitingMiddleware` | Enforces per-caller / per-method rate limits |
| `ResponseCachingMiddleware` | Caches read-only methods (`DEFAULT_CACHEABLE_METHODS`) in `MCP_CACHE_STORE_NAME` |
| `RetryMiddleware` | Retries transient failures on idempotent methods (`DEFAULT_RETRYABLE_METHODS`) |
| `TelemetryMiddleware` | Emits OpenTelemetry spans via `.span_manager` (`SpanManager.configure_tracer(...)` swaps tracers) |

Install `litestar-mcp[opentelemetry]` when enabling `MCPConfig(telemetry=TelemetryConfig(enable_spans=True))` or `TelemetryMiddleware`.

## Readiness Validation

Run `validate_mcp_readiness(app, ...)` in CI/tests (or `litestar mcp validate`) to catch JSON Schema 2020-12 errors, oversized names/descriptions, missing annotations, and OAuth misconfigurations:

```python
from litestar import Litestar
from litestar_mcp import validate_mcp_readiness


def check_mcp_app(app: Litestar) -> None:
    report = validate_mcp_readiness(
        app,
        strict=True,
        require_oauth=True,
        max_tool_description_length=300,
        require_annotations=True,
    )
    assert report.ok, report.issues
```

Focused helpers in `litestar_mcp.mcp.validator`: `validate_json_schema_2020_12`, `validate_tool_catalog`, and `validate_oauth_readiness` (returning `ReadinessReport` and `ValidationIssue` with `ValidationSeverity`).
