---
name: litestar-security
description: "Use when working with litestar_security, SecurityPlugin, SecurityConfig, SecureController, CurrentUser, Principal, SecurityContext, or requires_role/scope/tenant/capability/assurance. Not for basic Litestar Guards."
---

# Litestar Security (`0.10.2`)

`litestar-security` 0.10.2 separates authentication (*who is calling* on `auth=` / `opt={"auth": ...}`) from authorization (*what they may do* in `guards=[...]`). Policy helpers (`public`, `required`, `any_of`, `all_of`, `at_least`, `optional`, `exclude`, `mechanism`) take **mechanism names**; guard combinators (`requires_any_of`, `requires_all_of`, `requires_at_least`, `requires_one_of`) take **predicates**.

## Code Style Rules

- **Register `SecurityPlugin` last** in `Litestar(plugins=[...])` so it compiles routes from `QueuePlugin`, `AsyncAPIPlugin`, `VitePlugin`, `LitestarMCP`, and `AutowirePlugin`. Both `DefineMiddleware`-wrapped and bare `ASGIMiddleware` `SessionMiddleware` instances are detected.
- **Declare authentication with `SecureController`, `PublicController`, or `auth=`**; reserve `opt={"auth": ...}` for routers or third-party controllers. Nearest owner wins.
- **Keep authorization in `guards=[...]`.** Litestar's `security=` is reserved for OpenAPI projection from `auth`.
- **Set `scheme_name` and `security_scheme` on custom `AuthenticationMechanism`s** when OpenAPI is enabled.
- **Inject users with `CurrentUser[T]`** (rejects anonymous and userless service principals); `principal` (`NamedDependency[Principal[T]]`) and `security_context` (`NamedDependency[SecurityContext]`) remain available on public routes.
- **Authorize from `AuthorizationSnapshot`** (`FrozenDict`-backed, JSON/`msgspec`-serializable) built once per request by `authorization_resolver`. Expand hierarchical workspace roles additively in the resolver and never query the DB inside guards.
- **Exclude other plugins' routes by anchored path** in `SecurityConfig(exclude=[...])`, never OpenAPI (`/schema`, `/docs`) or `/.well-known` (already `public()`). Inspect compiled posture via `litestar security routes`.
- **Fail closed and isolate secrets:** return `VerificationUnavailable()` (`503`) on storage outages, derive distinct 32-byte keys with HKDF-SHA256, use `__Host-` cookie names when `secure=True`, and choose `forwarded_client_key(trusted_proxies=...)` behind proxies vs `trusted_client_key` on direct ingress.
- **Secure WebSockets with connect tokens** (`WebSocketConnectTokenIssuer`) and `WebSocketSecurityConfig(current_security_epoch=...)`.

## Quick Reference

### Plugin & Policy Setup

```python
from typing import ClassVar

from litestar import Litestar, get
from litestar.di import NamedDependency
from litestar_security import (
    AuthenticationPolicy,
    PublicController,
    SecureController,
    SecurityConfig,
    SecurityContext,
    SecurityPlugin,
    all_of,
    any_of,
    at_least,
    required,
    requires_any_of,
    requires_role,
    requires_scope,
)

policy_either = any_of("session", "api-key")
policy_both = all_of("api-key", "service-jwt")
policy_threshold = at_least(2, "session", "api-key", "service-jwt")


class HealthController(PublicController):
    path = "/health"

    @get("/")
    async def check(self, security_context: NamedDependency[SecurityContext]) -> dict[str, bool]:
        return {"authenticated": bool(security_context.evidence)}


class ReportsController(SecureController):
    path = "/reports"
    auth: ClassVar[AuthenticationPolicy] = required("session")
    guards = [requires_role("analyst")]

    @get("/", guards=[requires_any_of(requires_scope("read:all"), requires_scope("read:reports"))])
    async def list_reports(self) -> list[dict[str, str]]:
        return []


app = Litestar(
    route_handlers=[HealthController, ReportsController],
    plugins=[SecurityPlugin(SecurityConfig(wire_rename="camel", jwks_warmup_failure="lazy"))],
)
```

With mechanisms configured and no inherited policy, routes default to implicit `required()`.

### `0.9.5–0.10.2` Provider & Capability Highlights

| Capability | Key Symbols & Defaults | Details |
| --- | --- | --- |
| Multi-IAP & Federated | `SecurityConfig(iap=[...])` (`iap_configs`, accepts any non-text `Sequence`), `GoogleIAPConfig(name, issuer, subject_required, additional_claim_names, audience=GoogleIAPRequestAudience(...))`, canonical lowercase HTTPS + compressed IPv6 validation, `GoogleIAPClaims` (`workforce_identity`, `iam_principal`, `additional_claims`, nullable `subject`, `spiffe_id`), `NoCredentials` in `IdentityResolution`, `FrozenDict` blocks `__init__` re-init and attribute mutation | [Providers](references/providers.md) |
| Hybrid CSRF & `QUERY` | `public(issue_csrf_cookie=True)`, `SecurityConfig(csrf_exempt_header_credentials=True)`, `AuthenticationMechanism(header_credential=True)`, OAuth binding cookie (`__Host-litestar-security-oauth`) preservation, `SAFE_HTTP_METHODS` includes `"QUERY"`, bare `ASGIMiddleware` `SessionMiddleware` detection | [Authentication](references/authentication.md) |
| Local Revocation & Ops | `AccessTokenRevocationStore` (`access_token_revocation=` on `LocalAuth.tokens` / `LocalAuth.hybrid` / `LocalAuthConfig`, `revocation=` on `LocalBearerIdentityResolver`), `litestar_security.accounts.operations` | [Providers](references/providers.md) |
| WebSocket Origins & Expiry | `WebSocketSecurityConfig(allowed_native_origins=...)`, `WebSocketConnectTokenIssuer(..., allowed_native_origins=...)`, `WebSocketConnectAuthorization.credential_expires_at`, strict native-scheme and port-`0` rejection | [WebSockets](references/websockets.md) |
| JWKS & OIDC | `JWKSJWTVerifier`, `oidc_provider(..., jwks=...)`, per-token `audiences=` on `PyJWTVerifier.verify` / `verify_jwks_jwt`, `jwks_warmup_failure="lazy"` | [Providers](references/providers.md) |
| API Keys | `APIKeyConfig(prefix=..., accept_authorization_bearer=True)` with automatic bearer slot exclusion and `APIKey` / `APIKeyBearer` OpenAPI schemes | [Providers](references/providers.md) |
| OAuth & Step-Up | `OAuthConfig(callback_redirect=True, failure_redirect=...)`, `303` redirects, scoped `_CALLBACK_FAILURES`, `OAuthLifecycle.cancel_callback`, `OAuthEndpointConfig.response_scope_separator`, `encode_provider_tokens` / `decode_provider_tokens`, `StepUpOAuthAuthorizer.from_step_up_service` | [Providers](references/providers.md) |
| Passkeys & MFA | `PasskeyConfig(discoverable_authentication=True)`, `VerifiedPasskeyAuthentication`, `MFARequired.totp_method_ids` | [Providers](references/providers.md) |

### Reserved Dependencies & Status Codes

| Key | Type | Notes |
| --- | --- | --- |
| `principal` | `NamedDependency[Principal[User]]` | Envelope identity + user model |
| `security_context` | `NamedDependency[SecurityContext]` | Active session, evidence, snapshot, restrictions |
| `current_user` | `CurrentUser[User]` | Narrowing shortcut; rejects anonymous and service principals |
| `csp_nonce` | `csp_nonce` (`NamedDependency[str]`) | Present when `ContentSecurityPolicy.nonce_directives` is non-empty |
| `websocket_connect_tokens` | `NamedDependency[WebSocketConnectTokenIssuer]` | Route-aware WebSocket connect-token issuer |

Outcomes: authentication failure `401`, guard denial `403`, verification unavailable (fail closed) `503`.

<workflow>

## Workflow

1. **Install required extras**: core covers JWT/JWKS, API keys, IAP, and OIDC validation; add `[argon2]`, `[mfa]`, `[passkeys]`, or `[oauth]` as needed (no `[all]` extra).
2. **Configure providers**: wire local accounts, OAuth/OIDC, single/multi-IAP, API keys, passkeys, or service tokens ([Providers](references/providers.md)).
3. **Implement `authorization_resolver`**: async `resolve(principal)` returning `AuthorizationSnapshot` (with additive tenant-role expansion), `InvalidCredentials()`, or `VerificationUnavailable()` ([Authorization](references/authorization.md)).
4. **Register `SecurityPlugin` last**: attach app-wide `opt={"auth": ...}` only to your app router; exclude third-party plugin paths in `SecurityConfig(exclude=[...])` and verify with `litestar security routes` ([Composition](references/composition.md)).
5. **Harden secrets and headers**: enable `SecurityHeadersConfig.hardened()`, explicit CSP, HKDF-SHA256 subkeys, `__Host-` cookies, and `forwarded_client_key(trusted_proxies=...)` ([Hardening](references/hardening.md)).

</workflow>

<guardrails>

## Guardrails

- **Do not pass predicates to `any_of` / `all_of` / `at_least`.** Use `requires_any_of`, `requires_all_of`, `requires_at_least`, or `requires_one_of` for predicates.
- **Do not shadow reserved dependencies** (`principal`, `security_context`, `current_user`, `csp_nonce`, `websocket_connect_tokens`).
- **Do not perform I/O in guards.** Put DB lookups in `authorization_resolver` or `identity_resolver` and return `VerificationUnavailable()` on storage failures.
- **Do not set `opt={"exclude_from_csrf": False}` on `PublicController` (`auth = public()`) routes.** `public()` sets `exclude_from_csrf=True` and rejects `exclude_from_csrf=False`; use `public(issue_csrf_cookie=True)` on safe HTTP routes to bootstrap the CSRF cookie, or `auth: ClassVar[AuthenticationPolicy] = exclude()` on `SecureController` with `opt={"exclude_from_csrf": False}` on cookie-session `POST` routes (or `opt={"csrf_required": True}` per HTTP handler). See [Authentication](references/authentication.md).
- **Do not enable `SecurityConfig(csrf_exempt_header_credentials=True)` without native `CSRFConfig`.** It exempts only unsafe hybrid routes carrying verified `header_credential=True` mechanisms and keeps CSRF active when security, session, chunked-session, or OAuth browser-binding (`__Host-litestar-security-oauth`) cookies are present.
- **Do not pass ports or disallowed schemes to `WebSocketSecurityConfig(allowed_native_origins=...)`** (`about`, `blob`, `data`, `file`, `ftp`, `http`, `https`, `javascript`, `vbscript`, `ws`, `wss`), and do not use port `0` in HTTP(S) `allowed_origins`.
- **Do not omit `scheme_name` and `security_scheme` on custom `AuthenticationMechanism`s** when OpenAPI is enabled.
- **Do not put a layer-level policy above excluded routes, or add `/docs`, `/schema`, or `/.well-known` to `SecurityConfig.exclude`.**
- **Do not put bearer credentials in WebSocket query strings.** Use connect tokens or HttpOnly cookies with `WebSocketSecurityConfig(current_security_epoch=...)`.
- **Do not enable `MFAConfig(require_at_login=True)` before enrolling factors** (use `require_at_login="enrolled"`).
- **Do not hard-code or share raw protector keys.** Derive 32-byte subkeys with HKDF-SHA256 and retain previous keys through rotation.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] `SecurityPlugin` is registered **last** in `Litestar(plugins=[...])`.
- [ ] Routes declare policy via `auth=` or inherited `opt={"auth": ...}`; third-party plugin routes are excluded by anchored regex or wrapped.
- [ ] Authorization uses `guards=[...]` predicates against `AuthorizationSnapshot` (with additive tenant roles and `VerificationUnavailable()` on outages).
- [ ] Handlers inject `CurrentUser[T]`, `NamedDependency[Principal[T]]`, or `NamedDependency[SecurityContext]`.
- [ ] WebSockets verify connect tokens against handler name, exact `Origin`, and `current_security_epoch`.
- [ ] HKDF-derived keys, peppers, and `__Host-` cookies are configured from secret management.

</validation>

<example>

## Example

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
        return AuthorizationSnapshot(
            roles=frozenset(user.roles),
            scopes=frozenset(user.scopes),
        )


class SystemController(PublicController):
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


security_config = SecurityConfig[User](
    authorization_resolver=AppAuthorizationResolver(),
    headers=SecurityHeadersConfig.hardened(),
    exclude=["^/static"],
    wire_rename="camel",
    jwks_warmup_failure="lazy",
)

app = Litestar(
    route_handlers=[SystemController, OrdersController],
    plugins=[SecurityPlugin(config=security_config)],
)
```

</example>

## References Index

- **[Authentication](references/authentication.md)** — policy helpers, ownership layers, controller base classes, CSRF interaction.
- **[Authorization](references/authorization.md)** — snapshots (`FrozenDict`), resolvers, predicates, combinators, tenant checks, assurance.
- **[Providers](references/providers.md)** — 0.8–0.10.2 local accounts, access-token revocation, rate-limit operations, OAuth/OIDC, multi-IAP, API keys, JWKS, passkeys, capability tokens.
- **[Composition](references/composition.md)** — plugin order, excluding plugin routes, `.well-known`.
- **[Hardening](references/hardening.md)** — CSP, headers, HKDF subkeys, key rotation, client keys, MFA rollout.
- **[WebSockets](references/websockets.md)** — connect tokens, `current_security_epoch`, close codes, snapshot refresh.

## Official References

- <https://github.com/cofin/litestar-security>
- <https://pypi.org/project/litestar-security/>

## Shared Styleguide Baseline

- [General](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
