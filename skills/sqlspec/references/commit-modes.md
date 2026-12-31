# Commit Modes

Configure transaction middleware per adapter under `extension_config["<framework>"]["commit_mode"]`. ASGI extensions mount `SQLSpecTransactionMiddleware` with lazy connection checkout (requests that never access `db_session` or `db_connection` skip pool acquisition).

## Modes

| `commit_mode` | Behavior | Use when |
| --- | --- | --- |
| `"autocommit"` (default) | Commits on 2xx; rolls back on 3xx/4xx/5xx or unhandled exceptions. | Standard CRUD endpoints |
| `"autocommit_include_redirect"` | Commits on 2xx and 3xx; rolls back otherwise. | POST-then-redirect-to-GET, OAuth callbacks |
| `"manual"` | Checks out lazily and releases on exit; never auto-commits or rolls back. | Multi-commit handlers, driver-level autocommit, **required for BigQuery** |

BigQuery rejects `"autocommit"` and `"autocommit_include_redirect"` with `ImproperConfigurationError`.

## Status-Code Overrides

```python
config = AsyncpgConfig(
    connection_config={"dsn": "postgresql://app:app@localhost:5432/orders"},
    extension_config={
        "starlette": {
            "commit_mode": "autocommit",
            "extra_commit_statuses": {422},
            "extra_rollback_statuses": {201},
        }
    },
)
```

Evaluation order: `extra_commit_statuses` -> `extra_rollback_statuses` -> 2xx (plus 3xx when `include_redirect=True`). Pass `set[int]`, never put the same code in both.

## Gotchas

- **`autocommit` rolls back on 4xx/5xx and 3xx**: use `extra_commit_statuses` if a non-2xx handler must keep an audit write, or `autocommit_include_redirect` for `303` redirects.
- **`manual` still holds a transaction**: writes without `await db.commit()` discard on release.
- **Standalone Psycopg (`autocommit=False`)**: outside framework middleware, psycopg3 opens an implicit transaction and rolls back on session exit unless you call `commit()`, wrap in `transaction()` / `begin_transaction()`, or set `connection_config={"autocommit": True}`.
- **Background tasks**: under `202 Accepted`, autocommit commits and returns the connection before the task runs. Pass data, not the request session.
- **Per-config, not per-route**: register a second config with distinct keys for routes needing different commit modes (see [multi-database.md](multi-database.md)).
- Non-pooling adapters still work; `SQLSpecTransactionMiddleware` falls back to `create_connection()` / `close()`.
