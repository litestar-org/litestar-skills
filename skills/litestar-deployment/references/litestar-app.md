# Litestar App Deployment

- [ASGI Server Entry Point](#asgi-server-entry-point)
- [Health Check Endpoint](#health-check-endpoint)
- [Reverse Proxy Headers](#reverse-proxy-headers)
- [Google Cloud IAP Authentication](#google-cloud-iap-authentication)
- [Static Asset and Email Template Builds](#static-asset-and-email-template-builds)
- [Deployment Checklist](#deployment-checklist)

Production app wiring for Litestar ASGI services: server startup, probes, proxy headers, IAP JWT auth, and container asset builds.

## ASGI Server Entry Point

Set `LITESTAR_APP` to the application factory or instance and run Granian via `litestar run` (see `litestar-granian` for detailed server tuning):

```bash
export LITESTAR_APP="myapp.asgi:create_app"

litestar run --host 0.0.0.0 --port 8080 --workers 4 --runtime-threads 2 --runtime-mode mt --backpressure 64 --granian-access-log --respawn-failed-workers --workers-max-rss 512 --workers-kill-timeout 30
```

Register `GranianPlugin(static="auto")` on `Litestar(plugins=[...])` so `litestar run` uses the supervised Granian runner (forwarding `SIGINT`, `SIGTERM`, and `SIGHUP` with a `--workers-kill-timeout` drain window) and offloads static assets directly to Granian. Drop to uvicorn only when Granian's HTTP/2 behavior is incompatible with the deploy target.

```dockerfile
ENTRYPOINT ["tini", "--"]
CMD ["litestar", "run", "--host", "0.0.0.0", "--port", "8080"]
```

## Health Check Endpoint

Exclude `/health` from auth so Kubernetes, Cloud Run, and Railway probes receive `200 OK` without credentials:

```python
from litestar import Litestar, get
from litestar_granian import GranianPlugin


@get("/health", opt={"exclude_from_auth": True}, sync_to_thread=False)
def health_check() -> dict[str, str]:
    """Return service readiness status for platform health probes."""
    return {"status": "ok"}


app = Litestar(
    route_handlers=[health_check],
    plugins=[GranianPlugin(static="auto")],
)
```

With `litestar-security`, mark the route or controller with `auth=public()` (or subclass `PublicController`).

## Reverse Proxy Headers

- **With `litestar-vite` (`VitePlugin`)**: set `LITESTAR_TRUSTED_PROXIES="*"` (or proxy CIDRs) or pass `RuntimeConfig(trusted_proxies="*")` on `ViteConfig` so `ProxyHeadersMiddleware` applies `X-Forwarded-Proto`, `X-Forwarded-Host`, and `X-Forwarded-For`.
- **API-only Granian (no `litestar-vite`)**: wrap the ASGI app with `granian.utils.proxies.wrap_asgi_with_proxy_headers` (Granian has no `--proxy-headers` or `--forwarded-allow-ips` CLI flag):

```python
from functools import partial

from granian.utils.proxies import wrap_asgi_with_proxy_headers
from litestar import Litestar
from litestar_granian import GranianPlugin

app = Litestar(
    route_handlers=[health_check],
    plugins=[GranianPlugin(static="auto")],
    middleware=[
        partial(wrap_asgi_with_proxy_headers, trusted_hosts=["127.0.0.1", "10.0.0.0/8"]),
    ],
)
```

## Google Cloud IAP Authentication

### Option A: `litestar-security` (`GoogleIAPConfig`)

Prefer `litestar-security` to verify `X-Goog-IAP-JWT-Assertion` against Google's ES256 JWKS and compose with sessions or bearer tokens via `any_of("google-iap", "session")`:

```python
from datetime import timedelta

from litestar import Litestar
from litestar_security import (
    InvalidCredentials,
    Principal,
    SecurityConfig,
    SecurityPlugin,
    VerificationUnavailable,
)
from litestar_security.providers import CachedJWKSProvider, HttpxJWKSFetcher, JWKSSource
from litestar_security.providers.iap import GoogleIAPClaims, GoogleIAPConfig

IAP_JWKS = JWKSSource(
    issuer="https://cloud.google.com/iap",
    jwks_uri="https://www.gstatic.com/iap/verify/public_key-jwk",
    algorithms=frozenset({"ES256"}),
)


class IAPIdentityResolver:
    """Resolve GoogleIAPClaims into an application Principal."""

    def __init__(self, allowed_domains: frozenset[str]) -> None:
        self.allowed_domains = allowed_domains

    async def resolve(
        self,
        claims: GoogleIAPClaims,
    ) -> Principal[dict[str, str]] | InvalidCredentials | VerificationUnavailable:
        """Validate the hosted email domain and construct the principal."""
        email = (claims.email or "").strip().lower()
        if not email or email.rsplit("@", maxsplit=1)[-1] not in self.allowed_domains:
            return InvalidCredentials(code="unauthorized_domain")
        return Principal(
            id=claims.subject,
            display_name=email,
            user={"sub": claims.subject, "email": email},
        )


iap_config = GoogleIAPConfig(
    audience="/projects/123456789/global/backendServices/987654321",
    identity_resolver=IAPIdentityResolver(allowed_domains=frozenset({"example.com"})),
    jwks=CachedJWKSProvider(entries=[IAP_JWKS], fetcher=HttpxJWKSFetcher(), fetcher_owned=True),
    clock_skew=timedelta(seconds=30),
)

app = Litestar(
    route_handlers=[health_check],
    plugins=[SecurityPlugin(SecurityConfig(iap=iap_config))],
)
```

### Option B: Custom `AbstractAuthenticationMiddleware`

Without `litestar-security`, verify `X-Goog-IAP-JWT-Assertion` (ES256, issuer `https://cloud.google.com/iap`, required claims `exp`, `iat`, `aud`, `sub`) in a subclass of `AbstractAuthenticationMiddleware` (see `litestar` middleware docs for hooks):

| Variable | Default | Description |
| --- | --- | --- |
| `AUTH_IAP_ENABLED` | `false` | Enable IAP JWT authentication |
| `IAP_AUDIENCE` | `""` | Expected audience claim (required when enabled) |
| `AUTH_IAP_AUTO_PROVISION` | `false` | Auto-create users from IAP claims |
| `IAP_ALLOWED_DOMAINS` | `[]` | Email domain allowlist for auto-provisioned users |

```python
import asyncio
from collections.abc import Sequence
from typing import Any

import jwt
from litestar.connection import ASGIConnection
from litestar.exceptions import NotAuthorizedException
from litestar.middleware import AbstractAuthenticationMiddleware, AuthenticationResult

IAP_AUTH_HEADER_KEY = "X-Goog-IAP-JWT-Assertion"
IAP_ISSUER = "https://cloud.google.com/iap"


async def verify_iap_token(raw_token: str, audience: str | Sequence[str]) -> IAPToken:
    """Verify an IAP JWT using ES256 against Google's JWKS."""
    jwks_client = await get_jwks_client()
    signing_key = await jwks_client.get_signing_key(raw_token)
    token_data = await asyncio.to_thread(
        jwt.decode,
        raw_token,
        key=signing_key.key,
        algorithms=["ES256"],
        audience=audience,
        issuer=IAP_ISSUER,
        options={"require": ["exp", "iat", "aud", "sub"]},
    )
    return IAPToken(sub=token_data["sub"], email=token_data.get("email"))


class IAPAuthenticationMiddleware(AbstractAuthenticationMiddleware):
    """Authenticate via IAP header first, falling back to local Bearer JWT."""

    async def authenticate_request(
        self,
        connection: ASGIConnection[Any, Any, Any, Any],
    ) -> AuthenticationResult:
        """Verify X-Goog-IAP-JWT-Assertion or fall back to Authorization Bearer."""
        if self.iap_enabled and self.iap_audience:
            iap_token = connection.headers.get(IAP_AUTH_HEADER_KEY)
            if iap_token:
                token = await verify_iap_token(iap_token, self.iap_audience)
                user = await self.retrieve_iap_user_handler(token, connection)
                if user:
                    return AuthenticationResult(user=user, auth=token)
        if self.local_auth_enabled:
            auth_header = connection.headers.get("Authorization")
            if auth_header:
                return await self.authenticate_bearer_header(auth_header, connection)
        raise NotAuthorizedException()
```

Validate email domain against `IAP_ALLOWED_DOMAINS` before returning or auto-provisioning a user.

## Static Asset and Email Template Builds

Build frontend assets (`litestar-vite`) and email templates inside Docker so compiled outputs ship inside the Python wheel and can be offloaded to `GranianPlugin(static="auto")`:

```dockerfile
COPY --from=oven/bun:latest /usr/local/bin/bun /usr/local/bin/bun

WORKDIR /app/src/js/web
RUN bun install --frozen-lockfile
RUN uv run litestar assets build && bun run build:all

WORKDIR /app/src/js/templates
RUN bun install --frozen-lockfile && bun run build:emails
```

## Deployment Checklist

- Set `LITESTAR_APP` and `LITESTAR_TRUSTED_PROXIES` (or `wrap_asgi_with_proxy_headers`).
- Configure `AUTH_IAP_ENABLED`, `IAP_AUDIENCE`, and `IAP_ALLOWED_DOMAINS` when behind Cloud IAP.
- Build frontend assets and email templates inside Docker; use `tini` as PID 1 and run as UID `65532`.
- Expose `/health` unauthenticated on port `8080` (Cloud Run/GKE) or `8000`.
- Run background workers separately (`litestar workers run` for `litestar-saq` or `litestar queues run` / `run-consumer` for `litestar-queues`).
