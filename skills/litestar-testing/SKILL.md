---
name: litestar-testing
description: "Use when working with test_*.py, conftest.py, litestar.testing, TestClient, AsyncTestClient, create_test_client, create_async_test_client, anyio, Guard mocks, or DI overrides. Not for generic pytest."
---

# litestar-testing

Litestar testing patterns built on `pytest` + `anyio`: `AsyncTestClient` / `TestClient`, `create_async_test_client`, lifespan fixtures, DI overrides (`Provide` and Dishka), Guard/session/WebSocket/SSE/`ChannelsPlugin` testing, `RequestFactory`, and `subprocess_async_client`. For Vitest and Testing Library, see [`../litestar-styleguide/references/testing.md`](../litestar-styleguide/references/testing.md).

## Code Style Rules

- Follow [`../litestar-styleguide/references/python.md`](../litestar-styleguide/references/python.md) and [`../litestar-styleguide/references/testing.md`](../litestar-styleguide/references/testing.md) (function-based tests, `@pytest.mark.parametrize` over loops, one assertion concern per test).
- Use `@pytest.mark.anyio` with a **session-scoped** `anyio_backend` fixture returning `"asyncio"`; never mix AnyIO and `pytest-asyncio` auto modes.
- Prefer `AsyncTestClient[Litestar]` for new tests; always enter `AsyncTestClient` / `TestClient` as a context manager (`async with` / `with`) so `LifeSpanHandler` runs `on_startup`, `on_shutdown`, and plugin `lifespan` hooks.
- Follow the test-double ladder at public seams: prefer real ASGI/in-memory implementations and first-party ecosystem test doubles (`AsyncTestClient`, `RequestFactory`, `MemoryChannelsBackend`, `MemoryStore`, `InMemoryBackend`, `InMemoryQueueBackend`, `ImmediateExecutionBackend`, `InMemorySecurityBackend`, `FakeOAuthHTTPTransport`, `MockModelClient`, `StaticTokenVerifier`, `MemorySessionStore`, `pytest-databases` including `maildotnull_inbox` / `seaweedfs_service` / `garage_service`) over ad-hoc mocks.

## Quick Reference

### `AsyncTestClient` vs `TestClient`

| Client | Base Class | Lifespan Entry | Sessions | WebSockets |
| --- | --- | --- | --- | --- |
| `AsyncTestClient[Litestar]` | `httpx.AsyncClient` | `async with AsyncTestClient(app=app) as client:` | `await client.set_session_data(...)` / `get_session_data()` | `with await client.websocket_connect("/ws") as ws:` |
| `TestClient[Litestar]` | `httpx.Client` | `with TestClient(app=app) as client:` | `client.set_session_data(...)` / `get_session_data()` | `with client.websocket_connect("/ws") as ws:` |

Core constructor kwargs (shared by `create_async_test_client` / `create_test_client`):

- `base_url="http://testserver.local"` (must contain `.` or emits `UserWarning`)
- `raise_server_exceptions=True` (`False` converts unhandled exceptions to HTTP 500)
- `backend="asyncio"` (`"asyncio"` | `"trio"`), `backend_options=None`
- `session_config=None` (required when calling `set_session_data` / `get_session_data`)
- `root_path=""`, `timeout=None`, `cookies=None`

Both set `follow_redirects=True` and `headers={"user-agent": "testclient"}`. Template responses attach `response.template` and `response.context`.

### Overriding DI & Testing Guards (Match Your Stack)

Litestar has no mutable `app.dependency_overrides` registry; construct a fresh app or use `create_async_test_client` with replacement providers:

- **Native DI (`Provide` + `NamedDependency`)**: Pass replacement `dependencies={"svc": Provide(lambda: fake, sync_to_thread=False)}` to `create_app(...)` or `create_async_test_client(...)`. Always pass explicit `sync_to_thread=False` on sync test providers to avoid `LitestarWarning`.
- **Dishka (`Provider` + `make_async_container`)**: Pass override providers *after* `LitestarProvider()` and production providers (`make_async_container(LitestarProvider(), AppProvider(), FakeProvider())`). Handlers using `FromDishka[T]` require `@inject` / `DishkaRouter` + `setup_dishka(container, app)`.
- **Guards**: Test real guards via fake identity providers on a fresh app, or unit-test directly with `RequestFactory().get("/admin", user=...)` (populates `scope["litestar_app"]`).

### Sessions, WebSockets, SSE, Channels, & Subprocess Clients

| Surface | Idiom |
| --- | --- |
| **Sessions** | Pass the same `session_config` to both `middleware=[session_config.middleware]` and `AsyncTestClient(..., session_config=session_config)` |
| **WebSockets** | `with await async_client.websocket_connect("/ws") as ws:` — `WebSocketTestSession` methods are sync; server close raises `WebSocketDisconnect` |
| **SSE** | `async with client.stream("GET", "/sse") as resp:` then `async for line in resp.aiter_lines():` |
| **Channels** | `ChannelsPlugin(backend=MemoryChannelsBackend(), channels=["alerts"], create_ws_route_handlers=True)` |
| **Live Server** | `async with subprocess_async_client(workdir=tmp_path, app="main:app") as client:` |
| **Bodies / HTMX** | `json={...}`, `data={...}`, `content=b"..."`, `files={"file": ("a.txt", b"x", "text/plain")}`, `headers={"HX-Request": "true"}` |

See [Async Testing](references/async_testing.md) for runnable fixtures and [Isolation & Lifecycles](references/isolation-and-lifecycles.md) for `BlockingPortal` pool teardown, Dishka `ContextVar` isolation, two-event-loop `getfixturevalue`, `LoggingConfig.configure`, and mypyc driver proxying.

<workflow>

## Workflow

1. Add a session-scoped `anyio_backend` fixture returning `"asyncio"` in `conftest.py` and mark async tests with `@pytest.mark.anyio`.
2. Provide fresh `app` and `async with AsyncTestClient(app=app)` fixtures (or `create_async_test_client` for isolated controller/handler tests).
3. Layer in `pytest-databases` fixtures (`postgres_service`, `redis_service`, etc.) lazily only for tests that request them — never from unconditional `autouse=True` fixtures.
4. Override external I/O via DI (`Provide` or Dishka `Provider`) and use first-party test doubles (`InMemoryBackend`, `InMemoryQueueBackend`, `InMemorySecurityBackend`).
5. Parametrize input variations with `@pytest.mark.parametrize` (no `for` loops inside test bodies) and cover both HTMX (`HX-Request: true`) and error paths.
6. Run `pytest --cov=src --cov-fail-under=90` alongside the repository's configured static and code-health checks (`ruff`, `mypy`, `pyright`).

</workflow>

<guardrails>

## Guardrails

- **Enter test clients as context managers.** Reason: Skipping `async with` / `with` skips `LifeSpanHandler` so startup/shutdown hooks and plugin lifespans never run.
- **Keep `anyio_backend` at `scope="session"`.** Reason: Function-scoped `anyio_backend` triggers `ScopeMismatch` whenever a session-scoped async fixture is introduced.
- **Close pools created on `AsyncTestClient`'s `BlockingPortal` loop in lifespan `finally:`.** Reason: `AsyncTestClient` runs ASGI lifespans on a worker-thread event loop; unclosed portal pools leak connections across multi-file suites. See [Isolation & Lifecycles](references/isolation-and-lifecycles.md).
- **Re-bind worker/request `ContextVar`s inside HTTP middleware when combining Dishka with inline background tasks.** Reason: `BlockingPortal` copies main-loop `ContextVar`s into its thread, causing cross-loop pool hangs.
- **Never call `request.getfixturevalue(...)` for a session async fixture from inside an `async def` fixture.** Reason: Resolving an uninitialized session async fixture inside a running loop raises `RuntimeError: Runner.run() cannot be called from a running event loop`. Use a sync intermediate fixture.
- **Never annotate Dishka dependencies as `Inject[T] | None = None`.** Reason: `Union` breaks Dishka's `get_origin(hint) is Annotated` check and exposes an OpenAPI query param; use `param: Inject[T] = cast("Any", None)` for direct `.fn(...)` unit calls.
- **Isolate `DishkaRouter.register` class mutation.** Reason: `DishkaRouter` wraps `Controller.get_route_handlers` in place; isolated controller unit tests must restore it or call `setup_dishka(test_container, app)`. See `../litestar-autowire/references/testing.md`.
- **Pass `session_config` to `AsyncTestClient` before calling `get_session_data` / `set_session_data`.** Reason: Omitting it raises `ImproperlyConfiguredException`.
- **Never mock SQLAlchemy or SQLSpec internals.** Reason: Use `pytest-databases` or in-memory SQLite/DuckDB (or a delegating proxy for mypyc drivers); mocked queries hide SQL bugs.

</guardrails>

<validation>

### Validation Checkpoint

- [ ] `anyio_backend` fixture is `scope="session"` and returns `"asyncio"`
- [ ] `AsyncTestClient[Litestar]` / `create_async_test_client` is entered via `async with`
- [ ] `session_config` is supplied whenever `get_session_data` / `set_session_data` is used
- [ ] WebSocket tests use `with await client.websocket_connect(...) as ws:`
- [ ] External dependencies are overridden via DI or first-party test doubles (no mock-echo tests or private-API coupling)
- [ ] Variations use `@pytest.mark.parametrize` rather than `for` loops
- [ ] `pytest --cov=src --cov-fail-under=90` passes cleanly

</validation>

<example>

## Example

```python
# conftest.py
from collections.abc import AsyncGenerator

import pytest
from litestar import Litestar
from litestar.testing import AsyncTestClient
from litestar_email import EmailConfig
from litestar_queues import QueueConfig, WorkerConfig

pytest_plugins = ["pytest_databases.docker.postgres"]


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def async_client(postgres_service) -> AsyncGenerator[AsyncTestClient[Litestar], None]:
    from app import create_app
    from app.config import Settings

    settings = Settings(
        database_url=(
            f"postgresql+asyncpg://{postgres_service.user}:{postgres_service.password}"
            f"@{postgres_service.host}:{postgres_service.port}/{postgres_service.database}"
        ),
    )
    app = create_app(
        settings=settings,
        email_config=EmailConfig(backend="memory"),
        queue_config=QueueConfig(
            queue_backend="memory",
            execution_backend="immediate",
            worker=WorkerConfig(placement="external"),
        ),
    )
    async with AsyncTestClient(app=app) as client:
        yield client
```

```python
# tests/test_accounts.py
import pytest
from litestar import Litestar
from litestar.testing import AsyncTestClient


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("payload", "expected_status"),
    [
        ({"email": "alice@example.com", "name": "Alice"}, 201),
        ({"email": "", "name": "Alice"}, 400),
        ({"email": "alice@example.com", "name": ""}, 400),
    ],
)
async def test_create_account(
    async_client: AsyncTestClient[Litestar],
    payload: dict[str, str],
    expected_status: int,
) -> None:
    resp = await async_client.post("/api/accounts", json=payload)
    assert resp.status_code == expected_status
```

</example>

---

## References Index

- **[Async Testing](references/async_testing.md)** — `anyio` setup, `create_async_test_client`, sessions, WebSockets, SSE, `ChannelsPlugin`, `RequestFactory`, and `subprocess_async_client`.
- **[Isolation & Lifecycles](references/isolation-and-lifecycles.md)** — `BlockingPortal` pool cleanup, Dishka `ContextVar` & `Inject[T]` gotchas, two-event-loop `getfixturevalue`, `LoggingConfig.configure`, and mypyc driver proxying.
- **[litestar](../litestar/SKILL.md)** — Litestar fundamentals.
- **[pytest-databases](../pytest-databases/SKILL.md)** — Clientless container and embedded DB fixtures.
- **[polyfactory](../polyfactory/SKILL.md)** — Typed model, dataclass, and msgspec test factories.
- **[litestar-queues](../litestar-queues/SKILL.md)** — `InMemoryQueueBackend` + `ImmediateExecutionBackend` testing.
- **[litestar-email](../litestar-email/SKILL.md)** — `InMemoryBackend` / `backend="memory"` testing.
- **[litestar-saq](../litestar-saq/SKILL.md)** — SAQ task queue testing.
- **[litestar-autowire testing](../litestar-autowire/references/testing.md)** — Cache clearing and `DishkaRouter` isolation.

## Official References

- <https://docs.litestar.dev/2/usage/testing.html>
- <https://github.com/litestar-org/litestar>
- <https://docs.pytest.org/en/stable/>
- <https://anyio.readthedocs.io/en/stable/testing.html>

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Testing](../litestar-styleguide/references/testing.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
