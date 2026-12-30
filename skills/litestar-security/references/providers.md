# Providers Reference

Contents:

- [Provider Matrix and Extras](#provider-matrix-and-extras)
- [Local Accounts, Revocation, MFA, and Passkeys](#local-accounts-revocation-mfa-and-passkeys)
- [Multi-IAP and Federated Google IAP](#multi-iap-and-federated-google-iap)
- [JWKS, OIDC, and Untyped Access JWTs](#jwks-oidc-and-untyped-access-jwts)
- [Opaque OAuth 2.0 Bearer Tokens](#opaque-oauth-20-bearer-tokens)
- [API Keys and Capability Tokens](#api-keys-and-capability-tokens)

## Provider Matrix and Extras

Core installs (`httpx2>=2.14.0`, `litestar>=2.24.0`, `pyjwt[crypto]>=2.13`) cover JWT/JWKS, opaque bearer tokens, API keys, IAP, OIDC, and Apple verification. Optional extras (no `[all]`): `[argon2]`, `[mfa]`, `[passkeys]`, `[oauth]`.

| Provider | Configuration | Notes |
| --- | --- | --- |
| Local accounts | `LocalAuth.session` / `.tokens` / `.hybrid` | Sessions, bearer JWTs, or hybrid (`[argon2]`) |
| OAuth / OIDC / Apple | `OAuthConfig(...)` | See [oauth.md](oauth.md) |
| Protected Resource | `ProtectedResourceConfig(...)` | RFC 9728 metadata and `WWW-Authenticate` |
| Google IAP | `iap=GoogleIAPConfig(...) \| [...]` | Single or multi-IAP assertions |
| API keys | `APIKeyConfig(...)` | Digest-only store + optional Bearer extraction |
| Opaque Bearer | `OpaqueTokenSlot` in `CompositeBearerConfig` | Google `tokeninfo` or RFC 7662 introspection |
| Service tokens / Local JWKS | `ServiceTokenConfig` / `LocalJWKSConfig` | External workload JWTs / published public keys |
| MFA / Passkeys | `MFAConfig` / `PasskeyConfig` | TOTP + step-up / WebAuthn FIDO2 |

## Local Accounts, Revocation, MFA, and Passkeys

- **MFA:** `MFARequired` exposes `totp_method_ids: tuple[str, ...]`, `challenge`, `account_id`, `expires_at`, and `methods`.
- **Revocation:** Pass `AccessTokenRevocationStore` via `access_token_revocation=` on `LocalAuth.tokens`/`LocalAuth.hybrid`/`LocalAuthConfig` (or `revocation=` on `LocalBearerIdentityResolver`). `LocalAuth.session` rejects it at startup. Missing `jti` or `True` yields `InvalidCredentials()`; errors yield `VerificationUnavailable()`.
- **Rate-limit keys:** `LOGIN`, `LOGIN_MFA`, `REFRESH_ROTATE`, `RATE_LIMITED_OPERATIONS` in `litestar_security.accounts.operations`.
- **Passkeys:** `PasskeyConfig(discoverable_authentication=True)` (default) enables resident-key login yielding `VerifiedPasskeyAuthentication`.

```python
from litestar_security import MFAConfig, PasskeyConfig
from litestar_security.accounts import (
    AESGCMSecretProtector,
    LocalAuth,
    LocalAuthSecrets,
    RecoveryCodePepper,
    RegistrationMode,
    RegistrationPolicy,
    SecretProtectorKey,
    SessionBindingConfig,
    forwarded_client_key,
)

protector = AESGCMSecretProtector(active_key=SecretProtectorKey(key_version="v1", key=totp_protector_key))
local_auth = LocalAuth.session(
    accounts=security_backend,
    secrets=LocalAuthSecrets.session(purpose_token_pepper=purpose_token_pepper),
    binding=SessionBindingConfig(
        pepper=session_binding_pepper,
        max_age=86_400 * 7,
        secure=True,
        allow_insecure=False,
        cookie_name="__Host-app-binding",
    ),
    session_resolver=security_backend,
    password_hasher=password_hasher,
    registration=RegistrationPolicy(mode=RegistrationMode.PUBLIC, require_verification=True),
    route_prefix="/api/access",
    register_routes=True,
    rate_limiter=rate_limit_service,
    events=event_sink,
    client_key=forwarded_client_key(trusted_proxies=trusted_proxy_cidrs),
)
mfa = MFAConfig(
    store=mfa_service,
    secret_protector=protector,
    recovery_peppers=[RecoveryCodePepper(key_version="v1", key=recovery_code_pepper)],
    login_methods=security_backend,
    events=event_sink,
    step_up_store=step_up_service,
    require_at_login="enrolled",
    login_challenge_store=mfa_login_challenge_service,
    register_routes=True,
    route_prefix="/api/access",
    issuer="my-app",
)
passkeys = PasskeyConfig(
    store=passkey_store,
    challenge_store=webauthn_challenge_store,
    rp_id="app.example.com",
    origins=("https://app.example.com",),
    discoverable_authentication=True,
)
```

## Multi-IAP and Federated Google IAP

`SecurityConfig(iap=...)` accepts one `GoogleIAPConfig` or any non-text `Sequence` (exposed via `config.iap_configs`). Each entry needs a distinct `name` and `header_name`.

- **Canonical HTTPS authorities:** `issuer` and `GoogleIAPRequestAudience` require lowercase hostnames and compressed IPv6; reject userinfo, query/fragment, whitespace, port `0`, trailing colons, and leading-zero ports.
- **`GoogleIAPClaims`:** `normalized_subject`, nullable `subject` (`subject_required=False`), `is_service_account`, `spiffe_id`, `is_agent_identity`, `is_machine_principal`, `workforce_identity`, `iam_principal`, `additional_claims` (`FrozenDict`).
- **Outcomes:** `NoCredentials()` (fall through), `InvalidCredentials()` (reject), `VerificationUnavailable()` (`503`).

```python
from litestar_security import SecurityConfig
from litestar_security.providers import (
    CachedJWKSProvider,
    GoogleIAPConfig,
    GoogleIAPRequestAudience,
    HttpxJWKSFetcher,
    JWKSSource,
)

jwks_provider = CachedJWKSProvider(
    entries=[
        JWKSSource(
            issuer="https://cloud.google.com/iap",
            jwks_uri="https://www.gstatic.com/iap/verify/public_key-jwk",
            algorithms=frozenset({"ES256"}),
        )
    ],
    fetcher=HttpxJWKSFetcher(),
    fetcher_owned=True,
)
security_config = SecurityConfig(
    iap=[
        GoogleIAPConfig(
            name="google-iap",
            issuer="https://cloud.google.com/iap",
            audience=GoogleIAPRequestAudience(origins=frozenset({"https://app.example.com"})),
            identity_resolver=human_resolver,
            jwks=jwks_provider,
        ),
        GoogleIAPConfig(
            name="google-iap-workforce",
            header_name="X-Goog-IAP-Workforce-JWT-Assertion",
            issuer="https://cloud.google.com/iap",
            audience="/projects/123/global/backendServices/456",
            identity_resolver=workforce_resolver,
            jwks=jwks_provider,
            subject_required=False,
            additional_claim_names=frozenset({"workforce_pool_name"}),
        ),
    ],
    jwks_warmup_failure="lazy",
)
```

## JWKS, OIDC, and Untyped Access JWTs

- **`HttpxJWKSFetcher`:** Accepts `transport: httpx2.AsyncBaseTransport | None`, `allow_private_hosts=False`, and `allow_loopback_http=False` (strict `bool`; permits plain `http://` strictly for `127.0.0.1`, `::1`, and `localhost` emulators).
- **Shared cache:** Share one `CachedJWKSProvider` across `JWKSJWTVerifier` and `oidc_provider(..., jwks=jwks_provider)`. Use `jwks_warmup_failure="lazy"` when startup must survive unreachable JWKS hosts.
- **Untyped access tokens:** Set `allow_missing_token_type=True` on both `JWTValidationConfig` (requires `access_token_profile=True`) and `BearerSlotSelector`. Present `typ` headers (including `null` or `""`) must still match `token_types`, and `CompositeBearerConfig` rejects conflicting slots or multiple opted-in slots sharing an issuer.

## Opaque OAuth 2.0 Bearer Tokens

Use `OpaqueTokenSlot` inside `CompositeBearerConfig` (mixed JWT + opaque or opaque-only) for providers issuing opaque access tokens. Build with `CompositeBearerConfig.build(jwt_resolver, opaque_resolver=...)` or extend with `extend_composite_bearer(...)`. Contracts in `litestar_security.providers.jwt`: `OpaqueTokenClaims`, `OpaqueTokenValidationConfig`, `OpaqueTokenVerifier`, `SyncOpaqueTokenVerifier`, `normalize_opaque_verifier`.

### Google access tokens (`GoogleTokenInfoVerifier`)

Posts the token in the `Authorization` header (never query string) to `GOOGLE_TOKENINFO_ENDPOINT`, with optional `GOOGLE_USERINFO_ENDPOINT` enrichment:

```python
from datetime import timedelta

from litestar_security import Principal, SecurityConfig
from litestar_security.providers.jwt import (
    BearerSlotSelector,
    BearerTokenSlot,
    CompositeBearerConfig,
    OpaqueTokenClaims,
    OpaqueTokenSlot,
)
from litestar_security.providers.oauth import (
    GOOGLE_USERINFO_ENDPOINT,
    CachedOpaqueTokenVerifier,
    GoogleTokenInfoVerifier,
    OpaqueTokenCachePolicy,
)


class OpaqueUserResolver:
    async def resolve(self, claims: OpaqueTokenClaims) -> Principal[dict[str, str]]:
        key = f"{claims.issuer}:{claims.subject}"
        return Principal(id=key, display_name=claims.email if claims.email_verified else key, user={"id": key})


google_verifier = CachedOpaqueTokenVerifier(
    GoogleTokenInfoVerifier(
        audiences="1234567890-app.apps.googleusercontent.com",
        required_scopes=frozenset({"openid"}),
        userinfo_endpoint=GOOGLE_USERINFO_ENDPOINT,
    ),
    policy=OpaqueTokenCachePolicy(ttl=timedelta(seconds=60), maximum_entries=1024),
)
slot, mechanism = CompositeBearerConfig(
    mechanism_name="bearer",
    slots=(
        BearerTokenSlot(
            name="local-jwt",
            selector=BearerSlotSelector(issuers=frozenset({jwt_validation.issuer}), audiences=jwt_validation.audiences),
            verifier=jwt_verifier,
        ),
        OpaqueTokenSlot(name="google-oauth", verifier=google_verifier, prefixes=("ya29.",)),
    ),
).build(jwt_resolver, opaque_resolver=OpaqueUserResolver())
security = SecurityConfig(slots=(slot,), mechanisms=(mechanism,))
```

### RFC 7662 introspection (`OAuthIntrospectionVerifier`)

Supports `CLIENT_SECRET_BASIC` (RFC 6749 form-encoded), `CLIENT_SECRET_POST`, and resource-server `bearer_token` (`SecretStr` or sync callable), plus `userinfo_endpoint` enrichment (fails closed on conflicting `sub`). Pair with `OIDCDiscoveryClient`-populated `metadata.introspection_endpoint` / `metadata.userinfo_endpoint`.

```python
from litestar_security.providers.jwt import OpaqueTokenValidationConfig
from litestar_security.providers.oauth import (
    CachedOpaqueTokenVerifier,
    OAuthClientAuth,
    OAuthIntrospectionVerifier,
    SecretStr,
)

introspection = CachedOpaqueTokenVerifier(
    OAuthIntrospectionVerifier(
        OpaqueTokenValidationConfig(
            issuer=metadata.issuer, audiences=frozenset({"orders-api"}), required_scopes=frozenset({"orders:read"})
        ),
        introspection_endpoint=metadata.introspection_endpoint,
        userinfo_endpoint=metadata.userinfo_endpoint,
        client_id="orders-resource-server",
        client_secret=SecretStr(secret_value),
        client_auth=OAuthClientAuth.CLIENT_SECRET_BASIC,
    )
)
```

### Routing, caching, and resolver rules

- **JOSE isolation:** 3-segment JWS routes to `BearerTokenSlot`; malformed JWS and 5-segment JWE fail locally (`401`) without calling opaque verifiers.
- **Prefixes & OpenAPI:** `prefixes` cannot overlap each other or `APIKeyConfig(accept_authorization_bearer=True)` (max one catch-all `prefixes=()`). Any `OpaqueTokenSlot` omits `bearerFormat: "JWT"`. `SecurityPlugin` calls `aclose()` on shutdown.
- **Identity & cache:** Key on `(claims.issuer, claims.subject)` and check `claims.email_verified`. `CachedOpaqueTokenVerifier` hashes tokens (SHA-256), caches only `Authenticated`, coalesces lookups, caps TTL at `min(policy.ttl, expires_at - now)` (max 5m), and exposes `invalidate(token)`/`clear()`.
- **Max lifetime:** Leave `OpaqueTokenValidationConfig.maximum_lifetime=None` for Google `tokeninfo` (often omits `iat`).

## API Keys and Capability Tokens

Set `APIKeyConfig(accept_authorization_bearer=True)` to accept `Authorization: Bearer <prefix>_<key_id>_<secret>` alongside `X-API-Key` (isolated from JWT/opaque slots; emits `APIKey` and `APIKeyBearer` OpenAPI schemes). Rotate via `APIKeyService.issue(...)` / `.rotate(..., overlap=timedelta(hours=24))`.

Use `LocalKeyRing(issuer=..., active_signing_key=SigningKey(...))` with `mint_capability(...)` and `verify_capability(...)` for signed URLs. On `all_of("api-key", "service-jwt")` routes, subjects must match and grants intersect.
