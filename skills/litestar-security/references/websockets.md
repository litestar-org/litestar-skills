# WebSocket Reference

Contents:

- [Transport Rules and Origin Validation](#transport-rules-and-origin-validation)
- [Connect Tokens](#connect-tokens)
- [Security Epoch and Manual Control](#security-epoch-and-manual-control)
- [Close Codes](#close-codes)

## Transport Rules and Origin Validation

WebSocket authentication reuses the same principal, context, policy, and guards as HTTP.

- Browser cookie auth requires an **exact allowed `Origin`** from `allowed_origins` (canonical HTTP(S) origins; port `0` is rejected) or `allowed_native_origins` (canonical `scheme://host` webview origins without ports; rejects `about`, `blob`, `data`, `file`, `ftp`, `http`, `https`, `javascript`, `vbscript`, `ws`, and `wss`).
- Non-browser clients may pass `Authorization`. Bearer credentials in query strings are **prohibited**.
- Long-lived sockets should use a bounded detached authorization snapshot refresher plus a revocation source rather than holding a DB transaction open.

## Connect Tokens

One-time connect tokens are short-lived, HMAC-digested, bound to route, origin, and policy, and atomically consumed. Redemption and session lifetime are separate: `WebSocketConnectAuthorization.expires_at` governs the handshake redemption window (capped at `credential_expires_at` when expiring), while `credential_expires_at` preserves the issuing credential's expiry (including explicit `None` for non-expiring credentials). Omitting `credential_expires_at` falls back to `expires_at`. Custom stores must persist `credential_expires_at` verbatim (verified by `assert_websocket_connect_token_store_conformance`).

Configure `SecurityConfig(websocket=WebSocketSecurityConfig(connect_token_store=...))` to inject `WebSocketConnectTokenIssuer` into an authenticated mint endpoint. Always pass the **registered WebSocket handler name** and **exact browser Origin**:

```python
from typing import Any

from litestar import post
from litestar.di import NamedDependency
from litestar_security import (
    Principal,
    SecurityContext,
    WebSocketConnectTokenIssuer,
    required,
)


@post("/connect-tokens", auth=required())
async def mint_connect_token(
    principal: NamedDependency[Principal[Any]],
    security_context: NamedDependency[SecurityContext],
    security_epoch: NamedDependency[int],
    websocket_connect_tokens: NamedDependency[WebSocketConnectTokenIssuer],
) -> dict[str, str]:
    issued = await websocket_connect_tokens.issue(
        "reports.socket",
        principal=principal,
        context=security_context,
        origin="https://browser.example",
        security_epoch=security_epoch,
    )
    return {"connect_token": issued.value}
```

## Security Epoch and Manual Control

`security_epoch` must return the account's authoritative epoch so password resets and security events invalidate outstanding connect tokens. Local auth wires its account store automatically; custom setups pass an async callback to `WebSocketSecurityConfig(current_security_epoch=...)`:

```python
from litestar_security import WebSocketSecurityConfig

ws_config = WebSocketSecurityConfig(
    allowed_origins=frozenset({"https://app.example.com"}),
    allowed_native_origins=frozenset({"tauri://localhost"}),
    connect_token_store=connect_token_store,
    current_security_epoch=fetch_user_security_epoch,
)
```

For manual control, use `issue_websocket_connect_token()` and `WebSocketConnectTokenService`, passing `allowed_native_origins` to `WebSocketConnectTokenIssuer` for native webviews. `InMemoryWebSocketConnectTokenStore` is single-worker only.

## Close Codes

`WebSocketCloseCodes` maps outcomes to distinct codes so clients know whether to refresh or stop retrying:

| Outcome | Code | Meaning |
| --- | --- | --- |
| Unauthenticated | `4401` | Missing/invalid credential or expired connect token |
| Unauthorized | `4403` | Guard denial, missing role or scope |
| Verification Unavailable | `1013` | Fail-closed dependency outage |

For general Litestar WebSocket handlers, Channels, and SSE, see the `litestar` skill.
