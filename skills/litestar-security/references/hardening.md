# Hardening Reference

Contents:

- [Security Headers and CSP](#security-headers-and-csp)
- [Rate Limiting and Pinning](#rate-limiting-and-pinning)
- [Secrets and HKDF Subkeys](#secrets-and-hkdf-subkeys)
- [Protector Key Rotation](#protector-key-rotation)
- [MFA Rollout and Step-Up Binding](#mfa-rollout-and-step-up-binding)
- [Audit Events and Conformance Helpers](#audit-events-and-conformance-helpers)

## Security Headers and CSP

`SecurityHeadersConfig.hardened()` backfills HSTS, frame, content-type, and referrer headers onto every response including error responses; explicit handler headers keep precedence. CSP has no guessed allowlist:

| Mode | Behavior |
| --- | --- |
| Static `CSPMode.ENFORCE` | No send hook; enforces declared policy |
| Nonce CSP | At least 128 random bits per response via one native `before_send` hook |
| `CSPMode.REPORT_ONLY` | Emits `Content-Security-Policy-Report-Only` |

```python
from litestar import get
from litestar_security import csp_nonce, public
from litestar_security.headers import CSPMode, ContentSecurityPolicy, SecurityHeadersConfig

headers_config = SecurityHeadersConfig(
    csp=ContentSecurityPolicy(
        directives={"default-src": ["'self'"], "script-src": ["'self'"]},
        mode=CSPMode.ENFORCE,
        nonce_directives=("script-src",),
    ),
)


@get("/app", auth=public(), sync_to_thread=False)
def render_page(csp_nonce: csp_nonce) -> dict[str, str]:
    return {"nonce": csp_nonce}
```

CSRF rules live in [authentication.md#csrf-interaction](authentication.md#csrf-interaction).

## Rate Limiting and Pinning

Local auth protects sensitive routes via `StoreRateLimiter` and `RateLimitPolicy`. Reuse canonical keys from `litestar_security.accounts.operations` (`LOGIN`, `LOGIN_MFA`, `REGISTRATION`, `RECOVERY`, `PASSWORD_RESET`, `PASSWORD_VERIFY`, `VERIFICATION_RESEND`, `VERIFICATION_CONSUME`, `REFRESH_ROTATE`, `MFA_*`, `PASSKEY_*`, `RATE_LIMITED_OPERATIONS`). Use `UnlimitedRateLimiter` only behind edge limiting. Bucket IPs with `trusted_client_key` (direct peer) or `forwarded_client_key(trusted_proxies=...)` (`X-Forwarded-For` from trusted CIDRs only).

Pin issuer, audience, algorithms, redirect URIs, discovery origins, JWKS URLs, network egress, and IAP ingress. Keep `allow_loopback_http=False` outside local emulator tests, and keep retired verification keys through the maximum issued-token lifetime.

## Secrets and HKDF Subkeys

Store keys, peppers, client secrets, and session secrets in secret management. Derive distinct 32-byte subkeys with HKDF-SHA256 and a unique `info` label per purpose so no two subsystems share key material:

```python
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def derive_subkey(master_secret: str, info: bytes, *, length: int = 32) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=None, info=info).derive(master_secret.encode("utf-8"))


purpose_token_pepper = derive_subkey(secret_key, b"app.auth.purpose-token-pepper.v1")
recovery_code_pepper = derive_subkey(secret_key, b"app.auth.recovery-code-pepper.v1")
totp_protector_key = derive_subkey(secret_key, b"app.auth.totp-protector.v1")
session_binding_pepper = derive_subkey(secret_key, b"app.auth.session-binding-pepper.v1")
api_key_pepper = derive_subkey(secret_key, b"app.auth.api-key-pepper.v1")
session_cookie_secret = derive_subkey(secret_key, b"app.auth.session-cookie-secret.v1")
capability_signing_key = derive_subkey(secret_key, b"app.auth.capability-signing.v1")
```

Never log raw credentials, nonces, refresh tokens, API keys, recovery codes, passkey challenges, or MFA login challenges. Use shared atomic stores across workers and monitor `503` verification-unavailable outcomes.

## Protector Key Rotation

| Purpose | Construct |
| --- | --- |
| `MFAConfig.secret_protector` | `AESGCMSecretProtector` |
| OAuth transaction & account stores | `AESGCMOAuthTransactionProtector` |

Each key must be exactly 32 bytes from KMS or secret management. Add the previous key to `retained_keys` **before** promoting a new `active_key`. Build custom OAuth AEAD associated data with `oauth_transaction_associated_data(...)` and normalize timestamps with `aware_utc(...)`.

## MFA Rollout and Step-Up Binding

MFA step-up routes and `StepUpOAuthAuthorizer.from_step_up_service` derive `transport_digest` in order: `Authorization` header -> native security session identity -> `connection.get_session_id()` -> canonical JSON of non-empty `scope["session"]` -> raw `Cookie` fallback. This prevents Litestar `CookieBackendConfig` AES-GCM nonce re-encryption from invalidating step-up grants.

`MFAConfig.require_at_login` modes: `False` (step-up only), `"enrolled"` (phased rollout), `True` (every account). Always migrate with `"enrolled"` and enroll viable factors before switching to `True`. Ensure the MFA-login challenge store atomically burns revealed challenges.

## Audit Events and Conformance Helpers

Implement `SecurityEventSink` (`async def emit(self, event: SecurityEvent) -> None`) and pass it to `LocalAuth`, `MFAConfig`, and audit hooks. Verify custom stores and rate limiters with `litestar_security.testing`:

- `assert_rate_limiter_conformance`
- `assert_api_key_store_conformance`
- `assert_security_backend_conformance`
- `assert_session_registry_conformance`
- `assert_secret_protector_conformance`
- `assert_oauth_transaction_protector_conformance`
- `assert_websocket_connect_token_store_conformance` (verifies `credential_expires_at=None` round-trips)

For CORS, CSRF, and allowed-hosts middleware setup, see the `litestar` skill.
