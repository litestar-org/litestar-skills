# WebSocket Handlers, DI, Guards, and Channels Streaming

Contents:

- [Handler Forms](#handler-forms)
- [`WebSocket` API and Listeners](#websocket-api-and-listeners)
- [`@websocket_stream` and `send_websocket_stream`](#websocket_stream-and-send_websocket_stream)
- [DI in WebSocket Handlers](#di-in-websocket-handlers)
- [Auth Guards and Close Codes](#auth-guards-and-close-codes)
- [Subscribing to `ChannelsPlugin` and Decision Matrix](#subscribing-to-channelsplugin-and-decision-matrix)

## Handler Forms

| Decorator / Class | Signature | Lifecycle | Best For |
| --- | --- | --- | --- |
| `@websocket` | `async def`, `-> None`, requires `socket: WebSocket`; forbids `request`, `body`, `data` | Manual `accept()`, loop, `WebSocketDisconnect` | Bidirectional protocols, `ChannelsPlugin` streams |
| `@websocket_listener` / `WebsocketListener` | Sync or async, requires `data` (`socket` optional); forbids `request`, `body` | Auto-accepts, catches disconnect, decodes `data`, sends non-`None` return | RPC / chat loops |
| `@websocket_stream` / `send_websocket_stream` | Async generator `-> AsyncGenerator[T, None]` | Auto-accepts, streams items, cancels on disconnect when `listen_for_disconnect=True` | Server-to-client push streams |

## `WebSocket` API and Listeners

`WebSocket` subclasses `ASGIConnection` (`socket.connection_state`: `"init" | "connect" | "receive" | "disconnect"`):

- Handshake/close: `await socket.accept(subprotocols=None, headers=None)`, `await socket.close(code=WS_1000_NORMAL_CLOSURE, reason=None)`.
- Receive (raises `WebSocketDisconnect` on close): `receive_data(mode)`, `receive_text()`, `receive_bytes()`, `receive_json(mode="text")`, `receive_msgpack()`.
- Iterators (catch `WebSocketDisconnect` cleanly): `iter_data(mode)`, `iter_json(mode)`, `iter_msgpack()`.
- Send: `send_data(...)`, `send_text(...)` (accepts `str | bytes`), `send_bytes(...)`, `send_json(...)`, `send_msgpack(...)`.

```python
import msgspec
from litestar import WebSocket, websocket
from litestar.handlers import WebsocketListener, websocket_listener


class ChatIn(msgspec.Struct):
    text: str


class ChatOut(msgspec.Struct):
    reply: str


@websocket("/ws/echo")
async def echo_socket(socket: WebSocket) -> None:
    await socket.accept()
    async for payload in socket.iter_json():
        await socket.send_json({"echo": payload})


@websocket_listener("/ws/chat", receive_mode="text", send_mode="text")
async def chat_handler(data: ChatIn) -> ChatOut:
    return ChatOut(reply=f"ack:{data.text}")


class EchoListener(WebsocketListener):
    path = "/ws/listener"
    receive_mode = "text"
    send_mode = "text"

    async def on_accept(self, socket: WebSocket) -> None:
        await socket.send_text("ready")

    async def on_receive(self, data: str) -> str:
        return data
```

On `@websocket_listener`, do not combine `connection_lifespan` with `on_accept`, `on_disconnect`, or `connection_accept_handler` (`ImproperlyConfiguredException`). All three hooks support DI.

## `@websocket_stream` and `send_websocket_stream`

```python
import asyncio
from collections.abc import AsyncGenerator

from litestar import WebSocket, websocket
from litestar.handlers import send_websocket_stream, websocket_stream


@websocket_stream("/ws/ticks", mode="text", listen_for_disconnect=True)
async def tick_stream() -> AsyncGenerator[dict[str, int], None]:
    seq = 0
    while True:
        seq += 1
        yield {"seq": seq}
        await asyncio.sleep(1.0)


@websocket("/ws/custom-ticks")
async def custom_ticks(socket: WebSocket) -> None:
    await socket.accept()
    await send_websocket_stream(socket, tick_stream(), mode="text", close=True, listen_for_disconnect=True)
```

`listen_for_disconnect` defaults to `True` on `@websocket_stream` and `False` on `send_websocket_stream`. Never set `listen_for_disconnect=True` if reading from `socket` concurrently — it consumes and discards incoming frames (emits `LitestarWarning`).

## DI in WebSocket Handlers

- **Dishka**: connections live at `Scope.SESSION` (`socket.state.dishka_container`). To use `Scope.REQUEST` services per message, open a child container per operation (`async with session_container() as request_container:`). Decorate standalone handlers with `@inject_websocket` or register `WebsocketListener` on `DishkaRouter`.
- **Native `Provide`**: inject dependencies directly via `NamedDependency[T]` in the handler signature.

```python
from uuid import UUID

from dishka import AsyncContainer
from litestar import WebSocket, websocket
from litestar.params import FromPath


@websocket("/ws/workspaces/{workspace_id:uuid}/stream")
async def workspace_stream(socket: WebSocket, workspace_id: FromPath[UUID]) -> None:
    await socket.accept()
    session_container: AsyncContainer = socket.state.dishka_container
    async for message in socket.iter_json():
        async with session_container() as req_container:
            _ = (req_container, message, workspace_id)
```

## Auth Guards and Close Codes

Bypass HTTP-oriented CSRF/auth middleware with `opt={"exclude_from_csrf": True, "exclude_from_auth": True}` when running standalone WS guards. Browser `WebSocket` cannot attach `Authorization` headers, so prefer `JWTCookieAuth` / `SessionAuth` cookies or short-lived query tokens; non-browser clients can send `Authorization: Bearer`.

- Close code `4001`: authentication failure (missing/invalid token, inactive user).
- Close code `4003`: authorization failure (not a workspace member, wrong subject, insufficient role).

Apply shared auth on the controller (`guards = [requires_websocket_auth]`) and scope checks per handler (`requires_websocket_workspace_member`, `requires_websocket_subject`, `requires_websocket_global_access`). See [auth-and-guards.md](auth-and-guards.md).

## Subscribing to `ChannelsPlugin` and Decision Matrix

`subscriber.iter_events()` yields raw `bytes`; pass directly to `socket.send_text(event)` to avoid re-encoding JSON. For bidirectional WS + Channels I/O, use `subscriber.run_in_background(socket.send_text)`. For at-least-once worker publishes, deduplicate `idempotency_key` with a bounded set/deque (`maxlen=1024`) and track per-session counters (received, delivered, malformed, deduplicated, disconnects, errors).

```python
from uuid import UUID

from litestar import WebSocket, websocket
from litestar.channels import ChannelsPlugin
from litestar.di import NamedDependency
from litestar.exceptions import WebSocketDisconnect
from litestar.params import FromPath


@websocket("/ws/workspace/{workspace_id:uuid}")
async def ws_channels(
    socket: WebSocket,
    workspace_id: FromPath[UUID],
    channels: NamedDependency[ChannelsPlugin],
) -> None:
    await socket.accept()
    channel = f"workspace:{workspace_id}:events"
    async with (
        channels.start_subscription([channel]) as subscriber,
        subscriber.run_in_background(socket.send_text),
    ):
        try:
            while True:
                incoming = await socket.receive_json()
                await channels.wait_published(incoming, channels=[channel])
        except WebSocketDisconnect:
            return
```

| Use Case | Plain WS + Broker | `ChannelsPlugin` |
| --- | --- | --- |
| Single simple stream, few channels | Yes | — |
| History/backlog replay | — | Yes (`Memory` / `RedisChannelsStreamBackend`) |
| Publishing from SAQ/Queue workers or CLI | Manual broker client | Yes (shared backend) |
| Dynamic channels (`workspace:{uuid}`) | Yes | Yes (`arbitrary_channels_allowed=True`) |
| Auto-generated `/ws/{channel}` routes | — | Yes (`create_ws_route_handlers=True`) |

Avoid running plain WS broker code and `ChannelsPlugin` in parallel for the same channel namespace. See [channels-and-sse.md](channels-and-sse.md) and [auth-and-guards.md](auth-and-guards.md).
