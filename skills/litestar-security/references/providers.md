# litestar-security — Providers Reference (`0.10.2`)

A provider is where identity is established. Adding one makes its
authentication mechanism available; route policy decides where that mechanism
is accepted, and the application `authorization_resolver` loads grants for the
verified principal.

## Choosing a Provider

| Provider | Use for | Configuration |
| --- | --- | --- |
| Local accounts | Session cookies, bearer tokens, or hybrid; requires `[argon2]` (plus `[mfa]` for TOTP) | `SecurityConfig(local_auth=LocalAuth.session(...) / .tokens(...) / .hybrid(...))` |
| OAuth / OpenID Connect | Browser sign-in, account linking, OIDC identity, `303` callback redirects | `SecurityConfig(oauth=OAuthConfig(...))` |
| OAuth Protected Resource | RFC 9728 `/.well-known/oauth-protected-resource` metadata and `WWW-Authenticate` challenges | `SecurityConfig(protected_resource=ProtectedResourceConfig(...))` |
| Google IAP | Single or multi-IAP verification (`GoogleIAPConfig`, `GoogleIAPRequestAudience`, federated claims) | `SecurityConfig(iap=GoogleIAPConfig(...) \| [GoogleIAPConfig(...), ...])` |
| API keys | Machine/service clients with digest-only storage and optional `Bearer` prefix routing | `SecurityConfig(api_key=APIKeyConfig(...))` |
| Local JWKS | Exposing application public keys for issued JWTs | `SecurityConfig(local_jwks=LocalJWKSConfig(...))` |
| Service tokens | Validating incoming workload JWTs from external OIDC issuers | `SecurityConfig(service_token=ServiceTokenConfig(...))` |
| MFA | TOTP, recovery codes, step-up, and login MFA (`require_at_login=False \| "enrolled" \| True`) | `SecurityConfig(mfa=MFAConfig(...))` |
| Passkeys | WebAuthn FIDO2 registration, assertion, discoverable login, and step-up | `SecurityConfig(passkeys=PasskeyConfig(...))` |

## Installation Extras

Core install covers JWT/JWKS validation, API-key authentication, IAP
verification, and OIDC token verification.

| Install | Enables |
| --- | --- |
| `litestar-security[mfa]` | TOTP (`pyotp`), recovery codes, step-up; reference `AESGCMSecretProtector` uses core `cryptography` |
| `litestar-security[passkeys]` | WebAuthn passkeys |
| `litestar-security[oauth]` | OAuth/OIDC provider tree |
| `litestar-security[argon2]` | Argon2-backed local-password authentication |

Combine extras directly when multiple capabilities are needed (for example `litestar-security[argon2,mfa,passkeys]`); `litestar-security` defines no `[all]` extra.

## OAuth (`0.9.5` Callbacks, Scopes, Tokens & Step-Up)

`OAuthConfig` and `OAuthEndpointConfig` govern interactive OAuth/OIDC login, linking, and step-up flows:

- **`callback_redirect: bool = True` & `failure_redirect: str | None = None`**: Generated OAuth callbacks respond to browsers with `303 See Other` redirects to the transaction's `return_to` path (or `failure_redirect` with `?error=...` on callback failure). Set `callback_redirect=False` for JSON API responses.
- **Scoped `_CALLBACK_FAILURES` (`0.9.5`)**: Only expected OAuth callback failures (`InvalidOAuthCallback`, `OAuthProviderError`, `OAuthTransactionUnavailable`, `OAuthAccountError`, `NotAuthorizedException`, `ServiceUnavailableException`) map to `failure_redirect` redirects; unrelated `5xx`, `429`, or `403` errors propagate normally to Litestar exception handlers.
- **Cancelled provider callbacks**: Call `await oauth_service.cancel_callback(provider=..., state=..., request=...)` when the provider returns an error query param (`?error=access_denied`) so the transaction burns and redirects safely to its stored `return_to`.
- **Comma-delimited scope providers**: Set `OAuthEndpointConfig(response_scope_separator=",")` for providers (such as GitHub) that return comma-separated scope strings rather than space-separated scopes.
- **Protectors & token envelope serialization**: Wrap `ProviderTokenSet` values with `encode_provider_tokens(tokens)` / `decode_provider_tokens(payload)` before storing them behind an `OAuthTransactionProtector`, and build step-up OAuth authorizers via `StepUpOAuthAuthorizer.from_step_up_service(step_up_service, epochs=epoch_store)`.

```python
from litestar_security.providers import OAuthConfig
from litestar_security.providers.oauth import (
    AESGCMOAuthTransactionProtector,
    MemoryOAuthAccountStore,
    MemoryOAuthTransactionStore,
    OAuthClientAuth,
    OAuthEndpointConfig,
    OAuthTransactionProtectorKey,
    StepUpOAuthAuthorizer,
    decode_provider_tokens,
    encode_provider_tokens,
)

protector = AESGCMOAuthTransactionProtector(
    active_key=OAuthTransactionProtectorKey(
        "v2",
        application_secret_store.get_bytes("oauth-transaction-protector/v2"),
    ),
    retained_keys=(
        OAuthTransactionProtectorKey(
            "v1",
            application_secret_store.get_bytes("oauth-transaction-protector/v1"),
        ),
    ),
)
transactions = MemoryOAuthTransactionStore(protector=protector)
account_store = MemoryOAuthAccountStore(
    provider="github",
    client_id="github-client-id",
    protector=protector,
)

github_endpoint = OAuthEndpointConfig(
    name="github",
    client_id="github-client-id",
    client_secret=application_secret_store.get_secret("github-client-secret"),
    client_auth=OAuthClientAuth.CLIENT_SECRET_POST,
    authorization_endpoint="https://github.com/login/oauth/authorize",
    token_endpoint="https://github.com/login/oauth/access_token",
    revocation_endpoint=None,
    allowed_scopes=frozenset({"read:user", "user:email"}),
    required_scopes=frozenset({"read:user"}),
    response_scope_separator=",",
)

oauth_config = OAuthConfig(
    oauth_service=oauth_lifecycle,
    route_prefix="/auth",
    register_routes=True,
    callback_redirect=True,
    failure_redirect="/login",
)

step_up_authorizer = StepUpOAuthAuthorizer.from_step_up_service(
    step_up_service,
    epochs=security_epoch_store,
)
```

Retain the previous `OAuthTransactionProtectorKey` in `retained_keys` **before** promoting a new `active_key`, and verify custom protectors with `litestar_security.testing.assert_oauth_transaction_protector_conformance`.

## Local Accounts, Session Binding, MFA, and Passkeys

Compose `LocalAuth.session` (or `.tokens` / `.hybrid`) with `SessionBindingConfig` (`__Host-` cookie prefix when `secure=True`), `RegistrationPolicy`, `forwarded_client_key(trusted_proxies=...)` (versus `trusted_client_key`, which inspects only the direct peer without trusting `X-Forwarded-For`), `MFAConfig`, and `PasskeyConfig`:

- **MFA login challenges (`0.9.5`)**: When login requires TOTP, `MFARequired` includes `totp_method_ids: tuple[str, ...]` alongside `challenge`, `account_id`, `expires_at`, and `methods` so UIs can target enrolled authenticators directly.
- **Local access-token revocation (`0.10.0`)**: Pass an `AccessTokenRevocationStore` (`async def is_access_token_revoked(self, jti: str, *, subject: str) -> bool | VerificationUnavailable`) via `access_token_revocation=` on `LocalAuth.tokens`, `LocalAuth.hybrid`, or `LocalAuthConfig` (or `revocation=` on `LocalBearerIdentityResolver`). Session-only `LocalAuth.session` rejects it at startup. Missing `jti` (`claims.token_id is None`) or `True` yields `InvalidCredentials()`; exceptions or unexpected return values fail closed with `VerificationUnavailable()`.
- **Public rate-limit operation keys (`0.10.0`)**: Import standard operation keys (`LOGIN`, `LOGIN_MFA`, `REFRESH_ROTATE`, `RATE_LIMITED_OPERATIONS`, and MFA/passkey/password/recovery/verification keys) from `litestar_security.accounts.operations` when writing custom controllers.
- **Discoverable passkeys**: `PasskeyConfig(discoverable_authentication=True)` (default `True`) enables usernameless/resident-key passkey assertions yielding `VerifiedPasskeyAuthentication(account_id=..., evidence=...)`.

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

secret_protector = AESGCMSecretProtector(
    active_key=SecretProtectorKey(key_version="v1", key=totp_protector_key),
)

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
    registration=RegistrationPolicy(
        mode=RegistrationMode.PUBLIC,
        require_verification=True,
    ),
    route_prefix="/api/access",
    register_routes=True,
    rate_limiter=rate_limit_service,
    events=event_sink,
    client_key=forwarded_client_key(trusted_proxies=trusted_proxy_cidrs),
)

mfa = MFAConfig(
    store=mfa_service,
    secret_protector=secret_protector,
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

## Multi-IAP and Federated Google IAP (`0.8–0.10.2`)

`SecurityConfig(iap=...)` accepts either one `GoogleIAPConfig` or any non-`str`/`bytes` `Sequence` of `GoogleIAPConfig` entries (exposed via `config.iap_configs`), allowing distinct named mechanisms for human IAP ingress and federated/workload IAP ingress:

- **`GoogleIAPConfig` parameters**: `name` (distinct mechanism name, default `"google-iap"`), `header_name` (distinct header name when pairing multiple IAP configs, default `"X-Goog-IAP-JWT-Assertion"`), `issuer`, `subject_required` (`True` by default; set `False` for federated workforce identities without `sub`), `additional_claim_names`, and `audience=GoogleIAPRequestAudience(origins=...)` (validates request-derived host/origin audiences dynamically from `ASGIConnection`).
- **Canonical HTTPS authorities (`0.10.0–0.10.1`)**: Both `GoogleIAPConfig.issuer` and `GoogleIAPRequestAudience` origins enforce lowercase hostnames, reject userinfo/query/fragment/whitespace, reject port `0`, empty trailing colons, and leading-zero ports, and validate bracketed IPv6 literals with `ipaddress.IPv6Address` in compressed canonical form.
- **`GoogleIAPClaims` federated fields**: exposes `workforce_identity` (`GoogleIAPWorkforceIdentity`), `iam_principal`, `additional_claims` (`FrozenDict`, which rejects `__init__` re-initialization, `__setattr__`, and `__delattr__` with `TypeError` on empty and populated instances), nullable `subject: str | None`, `is_agent_identity`, `is_machine_principal`, and `spiffe_id` (reading `iam_principal` first, then `normalized_subject`; returning `None` when `external_identity` is set).
- **Resolver `IdentityResolution`**: an `identity_resolver.resolve(claims)` method returns `Principal[User] | NoCredentials | InvalidCredentials | VerificationUnavailable`. Return `NoCredentials()` to decline claims without failing the request when another mechanism can satisfy it, or `VerificationUnavailable()` when storage fails so routes fail closed with `503`.

```python
from datetime import timedelta

from litestar_security import (
    IdentityResolution,
    InvalidCredentials,
    NoCredentials,
    Principal,
    SecurityConfig,
    VerificationUnavailable,
)
from litestar_security.providers import (
    CachedJWKSProvider,
    GoogleIAPClaims,
    GoogleIAPConfig,
    GoogleIAPRequestAudience,
    HttpxJWKSFetcher,
    JWKSSource,
)

IAP_JWKS = JWKSSource(
    issuer="https://cloud.google.com/iap",
    jwks_uri="https://www.gstatic.com/iap/verify/public_key-jwk",
    algorithms=frozenset({"ES256"}),
)


class StatefulIAPIdentityResolver:
    def __init__(self, allowed_domains: frozenset[str], *, auto_provision: bool = True) -> None:
        self.allowed_domains = allowed_domains
        self.auto_provision = auto_provision

    async def resolve(self, claims: GoogleIAPClaims) -> IdentityResolution[User]:
        email = (claims.email or "").strip().lower()
        if not email:
            return NoCredentials() if claims.workforce_identity is None else InvalidCredentials()
        if email.rsplit("@", maxsplit=1)[-1] not in self.allowed_domains:
            return InvalidCredentials(code="unauthorized_domain")
        try:
            user = await load_or_provision_user(email, auto_provision=self.auto_provision)
        except Exception:
            return VerificationUnavailable()
        if user is None or not user.is_active:
            return InvalidCredentials()
        return Principal(id=str(user.id), display_name=user.email, user=user)


jwks_provider = CachedJWKSProvider(entries=[IAP_JWKS], fetcher=HttpxJWKSFetcher(), fetcher_owned=True)

human_iap = GoogleIAPConfig(
    name="google-iap",
    issuer="https://cloud.google.com/iap",
    audience=GoogleIAPRequestAudience(origins=frozenset({"https://app.example.com"})),
    identity_resolver=StatefulIAPIdentityResolver(allowed_domains=frozenset({"example.com"})),
    jwks=jwks_provider,
    subject_required=True,
    clock_skew=timedelta(seconds=30),
)

workforce_iap = GoogleIAPConfig(
    name="google-iap-workforce",
    header_name="X-Goog-IAP-Workforce-JWT-Assertion",
    issuer="https://cloud.google.com/iap",
    audience="/projects/123/global/backendServices/456",
    identity_resolver=workforce_resolver,
    jwks=jwks_provider,
    subject_required=False,
    additional_claim_names=frozenset({"workforce_pool_name"}),
)

security_config = SecurityConfig(
    iap=[human_iap, workforce_iap],
    jwks_warmup_failure="lazy",
    wire_rename="camel",
)
```

## JWKS, OIDC, and Per-Token Audience Verification

- **`JWKSJWTVerifier` & `oidc_provider(..., jwks=...)`**: Share a single `CachedJWKSProvider` across `JWKSJWTVerifier` and `oidc_provider(..., jwks=jwks_provider)` so discovery keys reuse one cache and fetcher lifecycle. Set `SecurityConfig(jwks_warmup_failure="lazy")` when startup must succeed if external JWKS endpoints are temporarily unreachable.
- **Per-token `audiences=`**: Pass `audiences=frozenset({...})` to `PyJWTVerifier.verify(token, now=..., audiences=...)` (or `verify_jwks_jwt(..., audiences=...)`) to narrow accepted audiences per route or tenant without instantiating separate verifier caches.

```python
from datetime import UTC, datetime

from litestar_security.providers import JWKSJWTVerifier, oidc_provider
from litestar_security.providers.jwt import JWTValidationConfig, PyJWTVerifier

jwt_verifier = JWKSJWTVerifier(
    config=JWTValidationConfig(
        issuer="https://auth.example.com",
        audiences=frozenset({"https://api.example.com"}),
    ),
    jwks=jwks_provider,
    jwks_uri="https://auth.example.com/.well-known/jwks.json",
)

oidc = oidc_provider(
    name="corp-oidc",
    client_id="client-123",
    client_secret=None,
    metadata=oidc_metadata,
    jwks=jwks_provider,
)

# Narrow audience check on a single PyJWTVerifier instance:
outcome = py_jwt_verifier.verify(
    raw_token,
    now=datetime.now(UTC),
    audiences=frozenset({"https://admin.example.com"}),
)
```

## API Keys (`accept_authorization_bearer` & OpenAPI)

Configure `APIKeyConfig` on `SecurityConfig(api_key=...)`. Setting `accept_authorization_bearer=True` lets clients send `Authorization: Bearer <prefix>_<key_id>_<secret>` in addition to `X-API-Key`:

- **Automatic bearer slot exclusion**: When `authorization.bearer` is also registered (e.g., JWT/OIDC bearer tokens), `AuthenticationRegistry` automatically wraps the bearer slot so tokens starting with `<prefix>_` yield `NoCredentials` on the JWT bearer slot and route exclusively to the API-key slot (`coexists_with_bearer_slot=True`).
- **OpenAPI schemes**: `APIKeyConfig` always emits the `APIKey` header scheme (`type="apiKey"`), and adds `APIKeyBearer` (`type="http"`, `scheme="bearer"`) when `accept_authorization_bearer=True`.

```python
from datetime import UTC, datetime, timedelta

from litestar_security.context import CredentialRestrictions
from litestar_security.providers import APIKeyConfig, APIKeyService
from litestar_security.providers.api_key import APIKeyCodec

api_key_config = APIKeyConfig(
    store=api_key_store,
    pepper=api_key_pepper,
    prefix="lsk",
    accept_authorization_bearer=True,
    identity_resolver=api_key_identity_resolver,
    usage_sink=api_key_usage_sink,
)

issuer = APIKeyService(
    config=APIKeyConfig(store=api_key_store, pepper=api_key_pepper, prefix="lsk"),
    codec=APIKeyCodec(pepper=api_key_pepper, prefix="lsk"),
    clock=lambda: datetime.now(UTC),
)

issued = await issuer.issue(subject_id=str(user.id), expires_at=None)
rotated = await issuer.rotate(
    current_key_id=issued.key_id,
    subject_id=str(user.id),
    restrictions=CredentialRestrictions(),
    expires_at=None,
    overlap=timedelta(hours=24),
)
```

## Purpose-Bound Capability Tokens (`LocalKeyRing`)

For short-lived signed URLs (such as signed file downloads), use `LocalKeyRing`
to mint and verify purpose-bound capability JWTs:

```python
from datetime import UTC, datetime, timedelta

from litestar_security import InvalidCredentials, VerificationUnavailable
from litestar_security.providers import LocalKeyRing, SigningKey

key_ring = LocalKeyRing(
    issuer="https://app.example.com",
    active_signing_key=SigningKey(key_id="local-1", algorithm="HS256", private_key=signing_secret),
)

token = await key_ring.mint_capability(
    purpose="signed-download",
    subject=str(user_id),
    audience="app-downloads",
    lifetime=timedelta(hours=1),
    claims={"workspace_id": str(workspace_id), "storage_path": "exports/report.csv"},
)

verified = await key_ring.verify_capability(
    token,
    purpose="signed-download",
    audience="app-downloads",
    now=datetime.now(UTC),
)
if isinstance(verified, (InvalidCredentials, VerificationUnavailable)):
    raise RuntimeError("Capability verification failed")
```

## Multi-Mechanism Routes

Because credential grants intersect rather than union, combining mechanisms
narrows rather than widens authority:

```python
from litestar import get

from litestar_security import all_of, required, requires_tenant_role


@get("/tenants/{tenant_id:str}/exports", auth=all_of("api-key", "service-jwt"))
async def tenant_exports(tenant_id: str) -> dict[str, str]:
    return {"tenant_id": tenant_id}


@get(
    "/tenants/{tenant_id:str}",
    auth=required(),
    guards=[requires_tenant_role(tenant_parameter="tenant_id", roles={"owner"})],
)
async def tenant_settings(tenant_id: str) -> dict[str, str]:
    return {"tenant_id": tenant_id}
```

Both credentials must resolve to the same subject, and the effective grants are
the intersection of what each carries.

## Cross-References

- **[Authentication](authentication.md)** — naming these mechanisms in policy.
- **[Authorization](authorization.md)** — turning a verified principal into grants.
- **[Hardening](hardening.md)** — pinning issuers, audiences, HKDF keys, and JWKS behavior.

## Official References

- <https://github.com/cofin/litestar-security/blob/main/docs/providers.rst>
- <https://github.com/cofin/litestar-security/blob/main/docs/jwt-and-jwks.rst>
- <https://github.com/cofin/litestar-security/blob/main/docs/accounts.rst>
- <https://github.com/cofin/litestar-security/blob/main/docs/resource-server.rst>
