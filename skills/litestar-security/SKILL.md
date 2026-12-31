---
name: litestar-security
description: "Authenticate and authorize Litestar apps with policies, guards, local auth, OAuth/Apple, IAP, API keys, JWTs, and opaque bearer tokens. Use when configuring SecurityPlugin or SecurityConfig. Don't use for basic Litestar Guards."
license: MIT
user-invocable: false
disable-slash-command: true
---

# litestar-security

`litestar-security` separates authentication (`auth=` / `opt={"auth": ...}` with mechanism names) from authorization (`guards=[...]` with predicates).

## Rules

- **Register `SecurityPlugin` last** in `Litestar(plugins=[...])` so it compiles routes from `QueuePlugin`, `AsyncAPIPlugin`, `VitePlugin`, `LitestarMCP`, and `AutowirePlugin`. It detects both `DefineMiddleware`-wrapped and bare `ASGIMiddleware` `SessionMiddleware`.
- **Declare policies with `SecureController`, `PublicController`, or `auth=`**; use `opt={"auth": ...}` only for routers or third-party controllers. Nearest owner wins; with mechanisms configured, unmarked routes default to `required()`.
- **Keep authorization in `guards=[...]`.** Never pass predicates to `any_of`/`all_of`/`at_least`; use `requires_any_of`/`requires_all_of`/`requires_at_least`/`requires_one_of`. Never do I/O in guards; `security=` is reserved for OpenAPI projection.
- **Resolve grants once per request** in `authorization_resolver` returning `AuthorizationSnapshot` (`FrozenDict`), `InvalidCredentials()`, or `VerificationUnavailable()` (`503`, fail closed).
- **Do not shadow reserved dependencies:** `CurrentUser[T]` (rejects anonymous/service principals), `principal`, `security_context`, `csp_nonce`, `websocket_connect_tokens`.
- **Set `scheme_name` and `security_scheme` together** on custom `AuthenticationMechanism`s under OpenAPI.
- **CSRF rules:** never set `exclude_from_csrf=False` under `PublicController`/`public()`; use `public(issue_csrf_cookie=True)` on safe routes or `SecureController` (`auth = exclude()`) with `exclude_from_csrf=False` on cookie `POST`s. `csrf_exempt_header_credentials=True` requires native `CSRFConfig` and preserves `__Host-litestar-security-oauth`.
- **Anchor `SecurityConfig(exclude=[...])`** only for third-party plugin routes (never `/docs`, `/schema`, `/.well-known`). Inspect posture via `litestar security routes`.
- **Secrets & MFA:** derive 32-byte keys with HKDF-SHA256, keep retired protector keys in `retained_keys`, use `__Host-` cookies when `secure=True`, use `forwarded_client_key(trusted_proxies=...)` behind proxies, and roll out `MFAConfig(require_at_login="enrolled")` before `True`.
- **Opaque bearer & JWT:** valid JWS routes to JWT slots only; malformed JWS/JWE fail locally (`401`); opaque prefixes cannot overlap each other or `APIKeyConfig(accept_authorization_bearer=True)`; key records on `(issuer, subject)`; leave `maximum_lifetime=None` for Google `tokeninfo`. `allow_missing_token_type=True` requires `access_token_profile=True` and matching selector/verifier opt-in.
- **Provider transports:** use `httpx2` (`FakeOAuthHTTPTransport`), never `httpx`. Do not register native-only `AppleOAuthProvider(client_secret=None)` in `OAuthProviderRegistration.apple()`.
- **WebSockets:** ban query-string bearer creds; use connect tokens, exact `allowed_origins` (no port `0`), `allowed_native_origins` (no ports/disallowed schemes), and `current_security_epoch`.
- **Testing:** use `InMemorySecurityBackend`, `LocalKeyRing`, `FakeOAuthHTTPTransport`, `FakeOAuthProvider`, and `litestar_security.testing` conformance helpers.

## Minimal Example

```python
from dataclasses import dataclass, field
from typing import ClassVar

from litestar import Litestar, get
from litestar_security import (
    AuthenticationPolicy,
    AuthorizationSnapshot,
    CurrentUser,
    Principal,
    PublicController,
    SecureController,
    SecurityConfig,
    SecurityHeadersConfig,
    SecurityPlugin,
    required,
    requires_any_of,
    requires_role,
    requires_scope,
)


@dataclass
class User:
    id: str
    username: str
    roles: list[str] = field(default_factory=list)
    scopes: list[str] = field(default_factory=list)


class AppAuthorizationResolver:
    async def resolve(self, principal: Principal[User]) -> AuthorizationSnapshot:
        if not principal.is_authenticated:
            return AuthorizationSnapshot()
        user = principal.require_user()
        return AuthorizationSnapshot(roles=frozenset(user.roles), scopes=frozenset(user.scopes))


class HealthController(PublicController):
    path = "/health"

    @get("/")
    async def health(self) -> dict[str, str]:
        return {"status": "ok"}


class OrdersController(SecureController):
    path = "/api/orders"
    auth: ClassVar[AuthenticationPolicy] = required("session")

    @get("/", guards=[requires_any_of(requires_scope("read:all"), requires_scope("read:orders"))])
    async def list_orders(self, current_user: CurrentUser[User]) -> dict[str, str]:
        return {"owner": current_user.username}

    @get("/admin", guards=[requires_role("admin")])
    async def admin_orders(self) -> list[dict[str, str]]:
        return []


app = Litestar(
    route_handlers=[HealthController, OrdersController],
    plugins=[
        SecurityPlugin(
            SecurityConfig[User](
                authorization_resolver=AppAuthorizationResolver(),
                headers=SecurityHeadersConfig.hardened(),
                exclude=["^/static"],
                wire_rename="camel",
                jwks_warmup_failure="lazy",
            )
        )
    ],
)
```

## References

| Read when you need | File |
| --- | --- |
| Policy helpers, ownership layers, `SecureController`/`PublicController`, custom mechanisms, CSRF rules, OpenAPI projection | [authentication.md](references/authentication.md) |
| `AuthorizationSnapshot` (`FrozenDict`), resolver pattern, guard predicates/combinators, tenant checks, `AssuranceTrait` | [authorization.md](references/authorization.md) |
| Local accounts, access-token revocation, rate-limit operations, multi-IAP, API keys, JWKS, untyped JWTs, opaque OAuth 2.0 bearer tokens (`GoogleTokenInfoVerifier`, `OAuthIntrospectionVerifier`, `CachedOpaqueTokenVerifier`), `LocalKeyRing` | [providers.md](references/providers.md) |
| `OAuthConfig` (`query`/`form_post`), `AppleOAuthProvider`, native iOS exchange, S2S notifications, protectors, `OIDCDiscoveryClient` endpoints, `StepUpOAuthAuthorizer` | [oauth.md](references/oauth.md) |
| Plugin order, `SecurityConfig(exclude=[...])`, `litestar security routes`, machine-only plugin surfaces, `/.well-known` | [composition.md](references/composition.md) |
| CSP, security headers, HKDF subkeys, key rotation, client keys, MFA rollout, step-up transport binding, conformance helpers | [hardening.md](references/hardening.md) |
| Connect tokens, `credential_expires_at`, `allowed_native_origins`, `current_security_epoch`, close codes | [websockets.md](references/websockets.md) |
