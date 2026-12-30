# OAuth, OIDC, and Sign in with Apple Reference

Contents:

- [Core OAuth Configuration and Callback Modes](#core-oauth-configuration-and-callback-modes)
- [Transaction Protectors, Helpers, and Step-Up](#transaction-protectors-helpers-and-step-up)
- [Sign in with Apple](#sign-in-with-apple)

## Core OAuth Configuration and Callback Modes

`OAuthConfig` and `OAuthEndpointConfig` govern browser OAuth/OIDC sign-in, account linking, and step-up flows:

- **`response_mode` (`"query"` | `"form_post"`):** `OAuthEndpointConfig` defaults to `"query"`; `AppleOAuthProvider` defaults to `"form_post"`. `OAuthConfig.response_mode` accepts one mode or both, or derives `.response_modes` from `OAuthLifecycleService.response_modes`. Explicit `response_mode` must cover every registered provider.
- **Generated callback routes:** Mounts `GET /oauth/{provider}/callback` (`name="oauth.callback"`, `auth=public()`) and/or `POST /oauth/{provider}/callback` (`name="oauth.callback.form_post"`, `auth=public()`, decoding `OAuthFormPostCallback` from URL-encoded body).
- **Browser binding cookie (`oauth_binding_cookie`):** Sets `SameSite=None; Secure; HttpOnly` on `__Host-litestar-security-oauth` for `form_post` flows and `SameSite=Lax` for `query`.
- **Redirects and scoped failures:** `callback_redirect=True` responds `303 See Other` to `return_to` (or `failure_redirect?error=...` for expected callback errors, letting unrelated `5xx`/`429`/`403` errors propagate). Set `callback_redirect=False` for JSON responses.
- **Cancelled callbacks:** `await oauth_service.cancel_callback(provider=..., state=..., request=..., response_mode=...)` burns the transaction and maps `access_denied` and `user_cancelled_authorize` to `?error=access_denied`.
- **PKCE, Basic auth, and client secrets:** `OAuthEndpointConfig` supports `use_pkce=True` (rejects `False` with `OAuthClientAuth.NONE`) and sync callable `client_secret` factories returning `SecretStr`. `OAuthProviderClient` form-encodes `client_id` and `client_secret` before HTTP Basic encoding per RFC 6749 Section 2.3.1 (while `GitHubOAuthProvider.revoke` stays on RFC 7617 Basic auth).
- **Comma-delimited scopes & redirectless exchange:** Set `response_scope_separator=","` for GitHub-style scope responses. `OAuthProviderClient.exchange_authorization_code(...)` exchanges native authorization codes without `redirect_uri`.
- **OIDC discovery metadata:** `OIDCDiscoveryClient` also parses and pins optional `introspection_endpoint` and `userinfo_endpoint` URLs onto `OIDCMetadata` under the same HTTPS/origin-pinning rules (used with `OAuthIntrospectionVerifier`; see [providers.md](providers.md)).

## Transaction Protectors, Helpers, and Step-Up

- **Envelope serialization:** Wrap `ProviderTokenSet` values with `encode_provider_tokens()` / `decode_provider_tokens()` behind an `OAuthTransactionProtector`.
- **Store helpers (`litestar_security.providers.oauth`):** `aware_utc(value)` enforces timezone-aware UTC `datetime`; `oauth_transaction_associated_data(state_digest, binding_digest, provider, *, purpose=None)` builds domain-separated AEAD associated data (`purpose` in `{None, "pkce", "nonce"}`, 32-byte digests).
- **Step-up authorizer:** `StepUpOAuthAuthorizer.from_step_up_service(step_up_service, epochs=epoch_store)` binds grants to stable session identity (`Authorization` -> native session identity -> server session ID -> canonical `scope["session"]` -> raw `Cookie` -> fail closed).
- **Transport testing (`httpx2`):** Outbound clients accept `transport: httpx2.AsyncBaseTransport | None`. Use `FakeOAuthHTTPTransport(responses=[httpx2.Response(...)])` and `FakeOAuthProvider` in tests.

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
)

protector = AESGCMOAuthTransactionProtector(
    active_key=OAuthTransactionProtectorKey("v2", application_secret_store.get_bytes("oauth/v2")),
    retained_keys=(OAuthTransactionProtectorKey("v1", application_secret_store.get_bytes("oauth/v1")),),
)
transactions = MemoryOAuthTransactionStore(protector=protector)
account_store = MemoryOAuthAccountStore(provider="github", client_id="github-client-id", protector=protector)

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
step_up_authorizer = StepUpOAuthAuthorizer.from_step_up_service(step_up_service, epochs=security_epoch_store)
```

Retain the previous `OAuthTransactionProtectorKey` in `retained_keys` before promoting a new `active_key`, and test custom protectors with `assert_oauth_transaction_protector_conformance`.

## Sign in with Apple

Apple uses ES256 client-secret JWTs (`AppleClientSecretSigner`, lifetime `1s..180d`), `response_mode="form_post"`, and `apple_jwks_source()`:

- **Web registration:** `OAuthProviderRegistration.apple(provider=apple_provider, redirect_uri=...)` rejects `client_secret=None`.
- **First-login `user` field:** Parsed via `parse_apple_user()` (4 KiB / depth 4 -> `AppleUserProfile` / `AppleUserName`); detect relay addresses with `is_private_relay_email(email)`.
- **Native iOS exchange:** Set `native_client_ids` (and optional `native_client_secrets` / `signer.for_client(bundle_id)`). Call `await apple_provider.exchange_native(identity_token=..., authorization_code=..., raw_nonce=..., user=...)` or `verify_identity_token(...)` when `client_secret=None`. `nonce` and `raw_nonce` are mutually exclusive; wire structs `AppleNativeExchange` and `AppleNativeUser` redact secrets in `__repr__`.
- **Server-to-Server webhooks:** Verify `AppleServerNotificationPayload` with `AppleServerNotificationVerifier(audiences=..., jwks=jwks)` returning `AppleServerNotification` (`AppleServerNotificationEventType`: `EMAIL_DISABLED`, `EMAIL_ENABLED`, `CONSENT_REVOKED`, `ACCOUNT_DELETE`), `InvalidCredentials`, or `VerificationUnavailable`.
- **Constants (`litestar_security.providers.oauth`):** `APPLE_ISSUER`, `APPLE_JWKS_URI`, `APPLE_AUTHORIZATION_ENDPOINT`, `APPLE_TOKEN_ENDPOINT`, `APPLE_REVOCATION_ENDPOINT`, `APPLE_DEFAULT_SCOPES`, `APPLE_PRIVATE_RELAY_DOMAIN`.

```python
from datetime import timedelta

from litestar_security import AppleClientSecretSigner, AppleOAuthProvider, AppleServerNotificationVerifier
from litestar_security.providers import CachedJWKSProvider, HttpxJWKSFetcher, apple_jwks_source
from litestar_security.providers.oauth import OAuthProviderRegistration

apple_jwks = CachedJWKSProvider(entries=[apple_jwks_source()], fetcher=HttpxJWKSFetcher(), fetcher_owned=True)
apple_signer = AppleClientSecretSigner(
    team_id="TEAM123456",
    key_id="KEY1234567",
    client_id="com.example.web",
    private_key=apple_p8_pem,
    lifetime=timedelta(minutes=5),
)
apple_provider = AppleOAuthProvider(
    client_id="com.example.web",
    client_secret=apple_signer,
    jwks=apple_jwks,
    native_client_ids=frozenset({"com.example.ios"}),
    native_client_secrets={"com.example.ios": apple_signer.for_client("com.example.ios")},
)
apple_registration = OAuthProviderRegistration.apple(
    provider=apple_provider,
    redirect_uri="https://app.example.com/auth/oauth/apple/callback",
)
apple_notifications = AppleServerNotificationVerifier(
    audiences=frozenset({"com.example.web", "com.example.ios"}),
    jwks=apple_jwks,
)
```
