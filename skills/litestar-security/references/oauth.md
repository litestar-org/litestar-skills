# litestar-security — OAuth, OIDC, and Sign in with Apple Reference

Interactive OAuth 2.0 / OIDC login, `form_post` callbacks, Sign in with Apple (web, native iOS, and Server-to-Server notifications), transaction protectors, and step-up authorization.

## Core OAuth Configuration & Callback Modes

`OAuthConfig` and `OAuthEndpointConfig` govern browser OAuth/OIDC sign-in, account linking, and step-up flows:

- **`response_mode` (`"query"` | `"form_post"`)**: `OAuthEndpointConfig` defaults to `"query"`; `AppleOAuthProvider` defaults to `"form_post"`. `OAuthConfig.response_mode` accepts `"query"`, `"form_post"`, or a collection of both, or derives `.response_modes` automatically from `OAuthLifecycleService.response_modes`. Explicit `response_mode` must cover every registered provider mode.
- **Generated callback routes**: `OAuthConfig` mounts `GET /oauth/{provider}/callback` (`name="oauth.callback"`, `auth=public()`) and/or `POST /oauth/{provider}/callback` (`name="oauth.callback.form_post"`, `auth=public()`, `Body(media_type=RequestEncodingType.URL_ENCODED)`, decoding `OAuthFormPostCallback`).
- **Browser binding cookie (`oauth_binding_cookie`)**: `OAuthLifecycleService` sets `SameSite=None; Secure; HttpOnly` on `__Host-litestar-security-oauth` for `form_post` registrations (cross-site `POST` from IdP) and `SameSite=Lax` for `query` registrations.
- **Redirects & scoped failures**: `callback_redirect=True` responds with `303 See Other` to `return_to` (or `failure_redirect` with `?error=...` for expected `_CALLBACK_FAILURES`, letting unrelated `5xx`, `429`, or `403` errors propagate). Set `callback_redirect=False` for JSON API responses.
- **Cancelled callbacks**: `await oauth_service.cancel_callback(provider=..., state=..., request=..., response_mode=...)` burns the transaction and maps `access_denied` and `user_cancelled_authorize` to `?error=access_denied`.
- **Optional PKCE & dynamic client secrets**: `OAuthEndpointConfig` supports `use_pkce: bool = True` (rejects `use_pkce=False` when `client_auth is OAuthClientAuth.NONE`) and callable `client_secret: SecretStr | OAuthClientSecretFactory | None` (sync callable returning `SecretStr`; rejects coroutine functions).
- **Comma-delimited scopes**: Set `OAuthEndpointConfig(response_scope_separator=",")` for providers (such as GitHub) returning comma-delimited scopes.
- **Redirectless code exchange**: `OAuthProviderClient.exchange_authorization_code(code=..., client_id=..., client_secret=..., scopes=..., now=...)` exchanges native authorization codes without sending `redirect_uri`.

## Transaction Protectors, Store Helpers & Step-Up

- **Envelope serialization**: Wrap `ProviderTokenSet` values with `encode_provider_tokens(tokens)` / `decode_provider_tokens(payload)` behind an `OAuthTransactionProtector`.
- **Store helpers (`litestar_security.providers.oauth`)**:
  - `aware_utc(value)` validates timezone-aware `datetime` values and normalizes them to UTC.
  - `oauth_transaction_associated_data(state_digest, binding_digest, provider, *, purpose=None)` builds domain-separated AEAD associated data (`purpose` in `{None, "pkce", "nonce"}`, validating 32-byte digests).
- **Step-up OAuth authorizer**: `StepUpOAuthAuthorizer.from_step_up_service(step_up_service, epochs=epoch_store)` binds step-up grants using stable session identity (precedence: `Authorization` header -> native security session identity -> server-side session ID -> deterministic JSON of non-empty `scope["session"]` -> raw `Cookie` header fallback -> fail closed), preventing `CookieBackendConfig` AES-GCM nonce rotation from invalidating step-up grants.
- **Transport testing (`httpx2`)**: All outbound provider clients (`OAuthProviderClient`, `GitHubOAuthProvider`, `AppleOAuthProvider`, `OIDCDiscoveryClient`) accept `transport: httpx2.AsyncBaseTransport | None`. Use `litestar_security.testing.FakeOAuthHTTPTransport(responses=[httpx2.Response(...)])` and `FakeOAuthProvider` in tests.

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

## Sign in with Apple (Web, Native iOS, & Server Notifications)

Sign in with Apple uses P-256 ES256 client-secret JWTs (`AppleClientSecretSigner`, lifetime bounded to `1s..180d`), `response_mode="form_post"`, and pinned Apple JWKS (`apple_jwks_source()`):

- **Web registration**: Register `OAuthProviderRegistration.apple(provider=apple_provider, redirect_uri=...)`. `OAuthProviderRegistration` rejects an `AppleOAuthProvider` constructed with `client_secret=None`.
- **First-login user payload**: Apple sends `user` JSON only on first consent in the `form_post` body. `OAuthLifecycleService.complete_callback(..., response_mode="form_post", user_payload=...)` parses it with `parse_apple_user()` (bounded 4 KiB / depth 4 JSON -> `AppleUserProfile` / `AppleUserName`) and detects relay addresses via `is_private_relay_email(email)`.
- **Native iOS exchange**: Configure `native_client_ids` (and optional `native_client_secrets` or `signer.for_client(bundle_id)`). Call `await apple_provider.exchange_native(identity_token=..., authorization_code=..., raw_nonce=..., user=...)` (or `verify_identity_token(...)` when `client_secret=None` for native-only verification). `nonce` and `raw_nonce` are mutually exclusive; `c_hash` and `azp` are validated when present. Wire structs: `AppleNativeExchange` and `AppleNativeUser` (`camelCase` wire casing, secrets redacted in `__repr__`).
- **Server-to-Server notifications**: Verify signed Apple webhook payloads (`AppleServerNotificationPayload`) with `AppleServerNotificationVerifier(audiences=..., jwks=jwks_provider)` returning `AppleServerNotification` (`AppleServerNotificationEventType`: `EMAIL_DISABLED`, `EMAIL_ENABLED`, `CONSENT_REVOKED`, `ACCOUNT_DELETE`), `InvalidCredentials`, or `VerificationUnavailable`.
- **Constants in `litestar_security.providers.oauth`**: `APPLE_ISSUER`, `APPLE_JWKS_URI`, `APPLE_AUTHORIZATION_ENDPOINT`, `APPLE_TOKEN_ENDPOINT`, `APPLE_REVOCATION_ENDPOINT`, `APPLE_DEFAULT_SCOPES`, `APPLE_PRIVATE_RELAY_DOMAIN`.

```python
from datetime import timedelta

from litestar_security import (
    AppleClientSecretSigner,
    AppleOAuthProvider,
    AppleServerNotificationVerifier,
)
from litestar_security.providers import CachedJWKSProvider, HttpxJWKSFetcher, apple_jwks_source
from litestar_security.providers.oauth import OAuthProviderRegistration

apple_jwks = CachedJWKSProvider(
    entries=[apple_jwks_source()],
    fetcher=HttpxJWKSFetcher(),
    fetcher_owned=True,
)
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

## Cross-References

- **[Providers](providers.md)** — local accounts, multi-IAP, JWKS, untyped JWT opt-in, API keys, capability tokens.
- **[Authentication](authentication.md)** — `POST /oauth/{provider}/callback` and CSRF coexistence.
- **[Hardening](hardening.md)** — protector key rotation, HKDF subkeys, and MFA step-up transport binding.

## Official References

- <https://github.com/cofin/litestar-security/blob/main/docs/providers.rst>
- <https://github.com/cofin/litestar-security/blob/main/docs/resource-server.rst>
