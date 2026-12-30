# Channels Plugin, Server-Sent Events, and Realtime Events

Contents:

- [SSE and `Stream`](#sse-and-stream)
- [`ChannelsPlugin` Configuration and API](#channelsplugin-configuration-and-api)
- [Backend Matrix](#backend-matrix)
- [Cross-Process Publishing](#cross-process-publishing)
- [Realtime Event Envelope and `RealtimePublisher`](#realtime-event-envelope-and-realtimepublisher)

## SSE and `Stream`

`ServerSentEvent` (`litestar.response`) subclasses `Stream`, sets `text/event-stream`, `Cache-Control: no-cache`, `Connection: keep-alive`, and `X-Accel-Buffering: no`, and cancels the generator on `http.disconnect`. Yield `ServerSentEventMessage(data, event, id, retry, comment)`, matching dicts, or `str | int | bytes`.

```python
from collections.abc import AsyncGenerator
from uuid import UUID

import msgspec
from litestar import get
from litestar.channels import ChannelsPlugin
from litestar.di import NamedDependency
from litestar.params import FromPath
from litestar.response import ServerSentEvent, ServerSentEventMessage, Stream


@get("/api/workspaces/{workspace_id:uuid}/events/sse", sync_to_thread=False)
def sse_events(
    workspace_id: FromPath[UUID],
    channels: NamedDependency[ChannelsPlugin],
) -> ServerSentEvent:
    async def gen() -> AsyncGenerator[ServerSentEventMessage, None]:
        channel = f"workspace:{workspace_id}:events"
        async with channels.start_subscription([channel], history=10) as subscriber:
            async for payload in subscriber.iter_events():
                yield ServerSentEventMessage(event="workspace.event", data=payload, retry=3000)

    return ServerSentEvent(gen(), event_type="workspace.event", retry_duration=3000, comment_message="connected")


class ReportSummary(msgspec.Struct):
    rows: int


@get("/api/reports/{report_id:str}")
async def get_report(report_id: FromPath[str], download: bool = False) -> ReportSummary | Stream:
    if download:
        return Stream(
            iter([b"id,status\n", f"{report_id},ready\n".encode()]),
            media_type="text/csv",
            headers={"Content-Type": "text/csv; charset=utf-8"},
        )
    return ReportSummary(rows=1)
```

**Union return gotcha**: on `-> Struct | Stream`, Litestar infers `MediaType.JSON` from the non-`Response` branch. Always set explicit `headers={"Content-Type": ...}` on the returned `Stream`.

## `ChannelsPlugin` Configuration and API

`ChannelsPlugin` (`litestar.channels`) manages backend lifespan and exposes `channels: ChannelsPlugin` via DI. You must pass either `channels=[...]` (exact string matches, no globs) or `arbitrary_channels_allowed=True` (`ImproperlyConfiguredException` otherwise).

Key options: `backend`, `channels`, `arbitrary_channels_allowed=False`, `create_ws_route_handlers=False`, `ws_handler_send_history=0` (negative = unbounded), `ws_handler_base_path="/"`, `ws_send_mode="text"|"binary"`, `subscriber_max_backlog`, `subscriber_backlog_strategy="backoff"|"dropleft"`, `subscriber_class`, `type_encoders`.

- `channels.publish(data, channels)` — sync enqueue (raises `RuntimeError` before startup).
- `await channels.wait_published(data, channels)` — awaits `backend.publish` directly (use in workers/scripts).
- `async with channels.start_subscription(channels, history=None) as subscriber:` — auto-unsubscribes on exit; consume via `subscriber.iter_events()` or `async with subscriber.run_in_background(on_event, join=True):`.

## Backend Matrix

| Backend (`litestar.channels.backends.*` / `sqlspec`) | History | Pick When |
| --- | --- | --- |
| `memory.MemoryChannelsBackend(history=N)` | Yes | Dev, tests, single-process apps. |
| `redis.RedisChannelsPubSubBackend(redis=...)` | No (`NotImplementedError`) | Redis already in stack; ephemeral fan-out. |
| `redis.RedisChannelsStreamBackend(history=N, redis=..., stream_ttl=...)` | Yes (Redis Streams) | Cross-process replay needed (`flush_all()` uses Lua, not Redis Cluster safe). |
| `asyncpg.AsyncPgChannelsBackend(dsn=...)` / `make_connection=` | No (`NotImplementedError`) | `asyncpg` app needing ephemeral PG `LISTEN`/`NOTIFY`. |
| `psycopg.PsycoPgChannelsBackend(pg_dsn=...)` | No (`NotImplementedError`) | `psycopg` v3 app needing ephemeral PG `LISTEN`/`NOTIFY` (note capital `P`). |
| `sqlspec.extensions.litestar.channels.SQLSpecChannelsBackend` | Safe no-op (`[]`) | App uses SQLSpec `events` (`listen_notify` / `table_queue`). |

In Litestar 2.25, `AsyncPgChannelsBackend` and `PsycoPgChannelsBackend` serialize `LISTEN`/`UNLISTEN` with an internal `asyncio.Lock`. Never pass `history > 0` or `ws_handler_send_history > 0` to backends without history support.

`SQLSpecChannelsBackend(spec.event_channel(config), channel_prefix="litestar", poll_interval=0.2, output_queue_capacity=1000)` hashes arbitrary channel names (`^[A-Za-z_][A-Za-z0-9_]*$`), supports `publish_many`, PG `NOTIFY` budget helpers (`notify_budget`, `measure`, `fits`), and `metrics_snapshot()` / `dropped_message_count` / `output_queue_depth`.

```python
from litestar import Litestar
from litestar.channels import ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend

channels = ChannelsPlugin(
    backend=MemoryChannelsBackend(history=60),
    arbitrary_channels_allowed=True,
    create_ws_route_handlers=True,
    ws_handler_base_path="/ws",
    ws_handler_send_history=10,
    subscriber_max_backlog=500,
    subscriber_backlog_strategy="dropleft",
)
app = Litestar(plugins=[channels])
```

## Cross-Process Publishing

Share the same backend across web processes, workers, and CLI scripts. In workers (`litestar-saq` / `litestar-queues`), call `await channels.wait_published(...)`. In standalone scripts, enter `async with channels:` around `wait_published`. Keep channel names scoped as `{scope}:{id}:{topic}` (`workspace:{uuid}:events`, `user:{uuid}:events`, `global:events`) using static factory methods.

```python
from litestar.channels import ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend


async def broadcast_once() -> None:
    plugin = ChannelsPlugin(backend=MemoryChannelsBackend(), arbitrary_channels_allowed=True)
    async with plugin:
        await plugin.wait_published({"type": "deploy.finished"}, "global:events")
```

## Realtime Event Envelope and `RealtimePublisher`

Use a typed `msgspec.Struct(..., rename="camel", kw_only=True)` envelope (omit `from __future__ import annotations` in modules defining `Struct`s) and validate scope/ID consistency in `__post_init__`:

```python
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

import msgspec
from litestar.channels import ChannelsBackend

RealtimeScope = Literal["workspace", "user", "global"]


class RealtimeActor(msgspec.Struct, rename="camel", kw_only=True):
    user_id: UUID | None = None
    source: Literal["user", "system"] = "system"


class RealtimeEntityRef(msgspec.Struct, rename="camel", kw_only=True):
    type: str
    id: str


class RealtimeEvent(msgspec.Struct, rename="camel", kw_only=True):
    event_type: str
    scope: RealtimeScope
    schema_version: str = "1.0"
    published_at: datetime = msgspec.field(default_factory=lambda: datetime.now(timezone.utc))
    workspace_id: UUID | None = None
    user_id: UUID | None = None
    actor: RealtimeActor | None = None
    entity: RealtimeEntityRef | None = None
    payload: dict[str, Any] = msgspec.field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.scope == "workspace" and self.workspace_id is None:
            raise ValueError("workspace_id is required for workspace scope")
        if self.scope == "user" and self.user_id is None:
            raise ValueError("user_id is required for user scope")


class RealtimeChannels:
    @staticmethod
    def workspace(workspace_id: UUID, topic: str = "events") -> str:
        return f"workspace:{workspace_id}:{topic}"

    @staticmethod
    def user(user_id: UUID, topic: str = "events") -> str:
        return f"user:{user_id}:{topic}"

    @staticmethod
    def global_channel(topic: str = "events") -> str:
        return f"global:{topic}"


class RealtimePublisher:
    def __init__(self, backend: ChannelsBackend) -> None:
        self.backend = backend

    async def publish_event(self, event: RealtimeEvent, channel: str | None = None) -> None:
        resolved = channel or (
            RealtimeChannels.workspace(event.workspace_id)
            if event.scope == "workspace" and event.workspace_id
            else RealtimeChannels.user(event.user_id)
            if event.scope == "user" and event.user_id
            else RealtimeChannels.global_channel()
        )
        await self.backend.publish(data=msgspec.json.encode(event), channels=[resolved])
```

Match scope ACLs to WS guards: `workspace` (member or superuser), `user` (authenticated subject only), `global` (role/policy authorized). Publish after DB writes commit so subscribers never observe rolled-back state. See [websockets.md](websockets.md) and [auth-and-guards.md](auth-and-guards.md).
