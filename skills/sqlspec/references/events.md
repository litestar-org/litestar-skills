# Event Channels

- [Transport Matrix](#transport-matrix)
- [Configuration & Lifecycle](#configuration--lifecycle)
- [Batch Publication & `EventMessage`](#batch-publication--eventmessage)
- [Oracle Native & Hub Shutdown Notes](#oracle-native--hub-shutdown-notes)
- [Durable Schema, Claim Primitives & Channels Fan-Out](#durable-schema-claim-primitives--channels-fan-out)

## Transport Matrix

| Transport | Delivery | Adapters |
| --- | --- | --- |
| `notify` (PG default) | Transient native notification; no replay/retry | `asyncpg`, `psycopg`, `psqlpy` |
| `notify_queue` | Durable competing-consumer queue + native wakeup | `asyncpg`, `psycopg`, `psqlpy` |
| `poll_queue` (other default) | Durable competing-consumer queue by polling | All adapters with an event store |
| `aq` / `txeventq` | Oracle Advanced Queuing / TxEventQ | `oracledb` |

Retired names `listen_notify`, `listen_notify_durable`, and `table_queue` raise `ImproperConfigurationError`.

## Configuration & Lifecycle

```python
from sqlspec.adapters.asyncpg import AsyncpgConfig
from sqlspec.extensions.events import AsyncEventChannel

config = AsyncpgConfig(
    connection_config={"dsn": "postgresql://localhost/app", "max_size": 5},
    extension_config={"events": {"backend": "notify_queue", "event_poll_interval": 1.0}},
)
channel = AsyncEventChannel(config)
try:
    await channel.subscribe("user_events")
    await channel.publish("user_events", {"type": "user.created", "user_id": "u-1"}, {"source": "accounts"})
    async for event in channel.iter_events("user_events"):
        await handle_event(event)
        await channel.ack(event.event_id)
finally:
    await channel.shutdown()
```

- Native PG listeners hold one dedicated pool connection: set `max_size >= 2` (`asyncpg`, `psycopg`) or `max_db_pool_size >= 2` (`psqlpy`) so publishing cannot deadlock.
- `event_poll_interval` wins over legacy `poll_interval` when both are set.
- `AsyncEventChannel` is not an async context manager — always call `await channel.shutdown()` in `finally`. `SyncEventChannel` does not expose `subscribe()`.
- `iter_events()` requires manual `ack()` / `nack()`. `listen(channel, handler, auto_ack=True)` auto-acks on success.

## Batch Publication & `EventMessage`

```python
event_ids = await channel.publish_many([("orders", {"id": "o-1"}, None), ("orders", {"id": "o-2"}, None)])
```

Returns IDs in input order. Batch-capable backends are atomic; Oracle native transports use an ordered non-atomic fallback.

`EventMessage` fields: `event_id: str`, `channel: str`, `payload: dict[str, Any]`, `metadata: dict[str, Any] | None`, `attempts: int`, `available_at: datetime`, `lease_expires_at: datetime | None`, `created_at: datetime` (no `message_id` or `timestamp`).

## Oracle Native & Hub Shutdown Notes

- `aq` and `txeventq` attach to pre-provisioned queues in Thin mode (JSON payloads require Oracle 21c+, `DBMS_AQADM`/`DBMS_AQ` privileges). `aq_queue` defaults to `SQLSPEC_EVENTS_QUEUE` and supports `{channel}` paired with `aq_channels` under `migration_mode="reconcile"`.
- `0.78.0`: `AsyncpgListenerHub` catches `asyncpg.InterfaceError` on released pool proxies and skips reconnecting during shutdown; `Oracle*AQHub.shutdown()` handles concurrent shutdown callers safely; `PsqlpyListenerHub` releases its lock before readiness probes.

## Durable Schema, Claim Primitives & Channels Fan-Out

- Schema controls: `manage_schema=False` (external migrations), `create_schema=False` (refuse auto-create). Unknown adapter-specific keys raise `ImproperConfigurationError`.
- Custom store helpers from `sqlspec.extensions.events`: `lock_clause(select_for_update=True, skip_locked=True)`, `row_limit_clause(dialect, n)`, `select_limit_prefix(dialect, n)`, `claim_verified(row, leased_until)`, and `EventRuntimeHints` (Spanner uses `cleanup_on_ack=False, use_run_in_transaction=True`, `EventsConfig.shard_count`, and `ROW DELETION POLICY`).
- For WebSocket/SSE fan-out in Litestar, wrap `AsyncEventChannel` in `SQLSpecChannelsBackend`:

```python
from litestar.channels import ChannelsPlugin
from sqlspec.extensions.events import AsyncEventChannel
from sqlspec.extensions.litestar.channels import SQLSpecChannelsBackend

channels_plugin = ChannelsPlugin(
    backend=SQLSpecChannelsBackend(AsyncEventChannel(channels_db_config), output_queue_capacity=1024),
    arbitrary_channels_allowed=True,
    create_ws_route_handlers=False,
)
```
