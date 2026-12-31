# Commit Modes and Transaction Boundaries

- [`commit_mode` (FastAPI, Flask, Starlette, Sanic)](#commit_mode-fastapi-flask-starlette-sanic)
- [Decision Matrix](#decision-matrix)
- [Litestar `before_send_handler`](#litestar-before_send_handler)
- [Failure Propagation and Pitfalls](#failure-propagation-and-pitfalls)

## `commit_mode` (FastAPI, Flask, Starlette, Sanic)

Non-Litestar configs declare `commit_mode: Literal["manual", "autocommit", "autocommit_include_redirect"] = "manual"`. Shared finalization helpers in `advanced_alchemy.utils.dependencies` (`should_commit_for_status`, `finalize_async_session`, `finalize_sync_session`, `finalize_sync_session_async`) run at request teardown:

- **`"manual"` (default)**: Extension creates and closes the session; your handler/service owns `commit()` and `rollback()`.
- **`"autocommit"`**: Commits on `200 <= status_code < 300`; rolls back on 3xx/4xx/5xx or exceptions.
- **`"autocommit_include_redirect"`**: Commits on `200 <= status_code < 400`; rolls back on 4xx/5xx or exceptions.

Sync configs run `commit()` / `rollback()` via `run_in_threadpool()` (FastAPI/Starlette) or executor (Sanic) with the same status predicate. Non-Litestar `commit_mode` has no custom status-code set; use `"manual"` when custom rules are needed.

```python
from advanced_alchemy.extensions.starlette import SQLAlchemyAsyncConfig

db_config = SQLAlchemyAsyncConfig(
    connection_string="postgresql+asyncpg://app:app@localhost:5432/orders",
    commit_mode="autocommit",
)
```

## Decision Matrix

| Situation | Mode |
| --- | --- |
| Standard REST endpoints ("2xx = success") | `autocommit` |
| Server-rendered POST-then-redirect (303/302) | `autocommit_include_redirect` |
| Multiple commit points, webhooks returning 200 on partial failure, or strict test control | `manual` |

## Litestar `before_send_handler`

Litestar configs do **not** have `commit_mode`. Set `before_send_handler`:

- Unset: close-only (manual commits).
- `"autocommit"`: commit 2xx.
- `"autocommit_include_redirects"` (plural): commit 2xx and 3xx.
- `async_autocommit_handler_maker(extra_commit_statuses={...}, extra_rollback_statuses={...})` (or sync equivalent); overlapping sets raise `ValueError`.

## Failure Propagation and Pitfalls

- **Autocommit failures propagate (`1.13+`)**: Failed `session.commit()` calls log at `ERROR`, roll back, close the session, and propagate (re-raised in Starlette/Litestar; HTTP 500 in Sanic) instead of returning a silent 2xx.
- **4xx / 5xx always roll back** under `autocommit`; switch to `manual` and commit explicitly if partial writes must persist.
- **303 redirects roll back** under plain `autocommit`; use `autocommit_include_redirect` (or plural in Litestar).
- **Never pass request sessions into background tasks**: cleanup closes the session before deferred work runs. Pass IDs/payloads and open a worker-owned session.
- **Transaction mode is per config, not per route**: handle exceptional routes with explicit commits instead of adding a fake bind.
