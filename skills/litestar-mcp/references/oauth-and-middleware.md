# OAuth 2.1, JSON-RPC Middleware, and Readiness Validation

## Built-In OAuth 2.1 (`litestar_mcp.mcp.auth`)

Install `litestar-mcp[oauth]` (`pyjwt[crypto]>=2.10.1`) to protect MCP endpoints with built-in OAuth 2.1 token verification, RFC 9728 Protected Resource Metadata, and optional upstream OAuth proxy routes (DCR / CIMD / PKCE). For applications already using `SecurityPlugin`, delegate via `MCPConfig(auth=required(...))` and `ProtectedResourceConfig` instead (see [`litestar-security`](../../litestar-security/SKILL.md)).

### Token Verifiers and `OAuthAuthConfig`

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

Available verifiers and helpers in `litestar_mcp.mcp.auth` (also re-exported from `litestar_mcp`):

| Surface | Purpose |
| --- | --- |
| `JWTVerifier` | Validates asymmetric JWTs (`RS256`, `ES256`, `PS256`, `EdDSA`) against `jwks_uri` or `public_key` with SSRF guards (`allow_insecure_http=False`, `allow_private_networks=False`) |
| `IntrospectionTokenVerifier` | Validates opaque bearer tokens via RFC 7662 token introspection |
| `StaticTokenVerifier` | Fixed token mapping (`Mapping[str, VerifiedToken \| Mapping[str, Any]]`) for unit tests and local dev |
| `OAuthMetadataConfig` | Serves RFC 9728 `ProtectedResourceMetadata` on root and scoped `/.well-known/oauth-protected-resource` routes |
| `OAuthProxyConfig` / `OAuthProxyService` | Proxies upstream OAuth providers (`github_oauth_provider`, `google_oauth_provider`, `oidc_provider`, `UpstreamOAuthProviderConfig`) with PKCE S256, DCR (`enable_dcr=True`), CIMD (`enable_cimd=True`), and redirect allowlists |
| `MCPOAuthMiddleware` | Enforces bearer token verification and emits RFC 9728 `WWW-Authenticate` challenges |

Always configure explicit `allowed_redirect_uris` or `allowed_redirect_hosts` on `OAuthProxyConfig` in production, and keep `allow_insecure_http=False` and `allow_private_networks=False` outside local loopback tests.

## JSON-RPC Middleware (`litestar_mcp.mcp.middleware`)

Attach middleware via `MCPConfig(middleware=[...])` (or directly on `JSONRPCRouter(middleware=...)`). Middleware wraps every JSON-RPC dispatch in order (`MCPMiddleware` base class):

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
| `ErrorHandlingMiddleware` | Maps unhandled tool/handler exceptions to structured JSON-RPC errors without leaking tracebacks |
| `LoggingMiddleware` | Emits structured method, latency, and status logs |
| `TimingMiddleware` | Measures per-request dispatch duration |
| `RateLimitingMiddleware` | Enforces per-caller / per-method request rate limits |
| `ResponseCachingMiddleware` | Caches read-only methods (`DEFAULT_CACHEABLE_METHODS`) in the `MCP_CACHE_STORE_NAME` Litestar store |
| `RetryMiddleware` | Retries transient failures on idempotent methods (`DEFAULT_RETRYABLE_METHODS`) |
| `TelemetryMiddleware` | Emits OpenTelemetry spans via its `.span_manager` (`SpanManager.configure_tracer(...)` sets a custom tracer) |

Install `litestar-mcp[opentelemetry]` when enabling `MCPConfig(telemetry=TelemetryConfig(enable_spans=True))` or `TelemetryMiddleware`.

## Readiness Validation (`litestar_mcp.mcp.validator`)

Run `validate_mcp_readiness(app, ...)` in tests or CI (or `litestar mcp validate` on the CLI) to catch JSON Schema 2020-12 issues, oversized tool names/descriptions, missing annotations, and OAuth misconfigurations before deployment:

```python
from litestar import Litestar
from litestar_mcp import LitestarMCP, MCPConfig, validate_mcp_readiness


def check_mcp_app(app: Litestar) -> None:
    """Assert an MCP application passes strict readiness validation."""
    report = validate_mcp_readiness(
        app,
        strict=True,
        require_oauth=True,
        max_tool_description_length=300,
        require_annotations=True,
    )
    assert report.ok, report.issues
```

Additional focused validators in `litestar_mcp.mcp.validator`: `validate_json_schema_2020_12`, `validate_tool_catalog`, and `validate_oauth_readiness` (returning `ReadinessReport` and `ValidationIssue` entries with `ValidationSeverity`).
