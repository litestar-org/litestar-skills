# Testing Litestar Applications

Contents:

- [Async Setup and Test Clients](#async-setup-and-test-clients)
- [DI Overrides (`Provide` and Dishka)](#di-overrides-provide-and-dishka)
- [Guards and `RequestFactory`](#guards-and-requestfactory)
- [Sessions, WebSockets, SSE, Channels, and Subprocess Clients](#sessions-websockets-sse-channels-and-subprocess-clients)
- [Isolation, Event Loops, and Common Traps](#isolation-event-loops-and-common-traps)

## Async Setup and Test Clients

Use `@pytest.mark.anyio` with a **session-scoped** `anyio_backend` fixture returning `"asyncio"` (it is a fixture, not a `pytest.ini` option; do not mix AnyIO and `pytest-asyncio` auto modes). Always enter `AsyncTestClient` (`async with`) or `TestClient` (`with`) so `LifeSpanHandler` runs `on_startup`, `on_shutdown`, and plugin `lifespan` hooks. Prefer `AsyncTestClient[Litestar]` for new tests.

| Helper | Lifespan Entry | WebSockets | Sessions |
| --- | --- | --- | --- |
| `AsyncTestClient[Litestar]` | `async with AsyncTestClient(app=app) as c:` | `with await c.websocket_connect("/ws") as ws:` | `await c.set_session_data(...)` / `get_session_data()` |
| `TestClient[Litestar]` | `with TestClient(app=app) as c:` | `with c.websocket_connect("/ws") as ws:` | `c.set_session_data(...)` / `get_session_data()` |
| `create_async_test_client` | `async with create_async_test_client([h], ...) as c:` | same as `AsyncTestClient` | same as `AsyncTestClient` |
| `create_test_client` | `with create_test_client([h], ...) as c:` | same as `TestClient` | same as `TestClient` |

Shared kwargs: `base_url="http://testserver.local"` (must contain `.` or warns), `raise_server_exceptions=True`, `backend="asyncio"`, `backend_options=None`, `session_config=None`, `root_path=""`, `timeout=None`, `cookies=None`. `create_*_test_client` also accept `Litestar(...)` kwargs (`dependencies`, `guards`, `middleware`, `plugins`, `stores`, `state`, `lifespan`, `exception_handlers`, `debug=True`). Template responses attach `response.template` / `response.context`.

```python
import pytest
from litestar import get
from litestar.testing import create_async_test_client


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@get("/items/{item_id:int}")
async def get_item(item_id: int) -> dict[str, int]:
    return {"id": item_id}


@pytest.mark.anyio
@pytest.mark.parametrize(("path", "expected"), [("/items/1", 200), ("/items/bad", 404)])
async def test_get_item(path: str, expected: int) -> None:
    async with create_async_test_client([get_item]) as client:
        assert (await client.get(path)).status_code == expected
```

Test-double ladder at public seams: (1) real ASGI/in-memory DB, (2) official fakes/containers (`MemoryChannelsBackend`, `MemoryStore`, `InMemoryBackend`, `InMemoryQueueBackend`, `ImmediateExecutionBackend`, `InMemorySecurityBackend`, `FakeOAuthHTTPTransport`, `MockModelClient`, `StaticTokenVerifier`, `pytest-databases`), (3) narrow protocol stub, (4) `spec` mock only as a last resort. Avoid mock-echo tests and private `_` assertions.

## DI Overrides (`Provide` and Dishka)

Litestar has no mutable `app.dependency_overrides`. Construct a fresh app or pass replacement providers to `create_async_test_client`:

- **Native DI**: `dependencies={"svc": Provide(lambda: fake, sync_to_thread=False)}` (`sync_to_thread=False` avoids `LitestarWarning` on sync providers).
- **Dishka**: append override `Provider`s **after** `LitestarProvider()` and production providers in `make_async_container(...)`, call `setup_dishka(container=container, app=app)`, and `await container.close()` in fixture teardown.

```python
import pytest
from dishka import Provider, Scope, make_async_container, provide
from dishka.integrations.litestar import FromDishka, LitestarProvider, inject, setup_dishka
from litestar import Litestar, get
from litestar.di import NamedDependency, Provide
from litestar.testing import AsyncTestClient, create_async_test_client


class Greeter:
    async def greet(self) -> str:
        return "fake"


@get("/native")
async def native_route(svc: NamedDependency[Greeter]) -> dict[str, str]:
    return {"value": await svc.greet()}


class FakeProvider(Provider):
    scope = Scope.REQUEST

    @provide
    def greeter(self) -> Greeter:
        return Greeter()


@get("/dishka")
@inject
async def dishka_route(svc: FromDishka[Greeter]) -> dict[str, str]:
    return {"value": await svc.greet()}


@pytest.mark.anyio
async def test_overrides() -> None:
    async with create_async_test_client(
        [native_route],
        dependencies={"svc": Provide(Greeter, sync_to_thread=False)},
    ) as client:
        assert (await client.get("/native")).json() == {"value": "fake"}

    container = make_async_container(LitestarProvider(), FakeProvider())
    app = Litestar(route_handlers=[dishka_route])
    setup_dishka(container=container, app=app)
    async with AsyncTestClient(app=app) as client:
        assert (await client.get("/dishka")).json() == {"value": "fake"}
    await container.close()
```

## Guards and `RequestFactory`

Unit-test guards directly with `RequestFactory` (`get`/`post`/`put`/`patch`/`delete` accepting `user`, `auth`, `session`, `state`, `headers`, `cookies`, `query_params`, `path_params`, `data`, `request_media_type`). `request.app` reads `scope["litestar_app"]` (not `scope["app"]`); `RequestFactory(app=app)` sets it automatically.

```python
import pytest
from litestar.connection import ASGIConnection
from litestar.exceptions import PermissionDeniedException
from litestar.handlers import BaseRouteHandler
from litestar.testing import RequestFactory


def requires_admin(connection: ASGIConnection, _: BaseRouteHandler) -> None:
    if not connection.user or connection.user.get("role") != "admin":
        raise PermissionDeniedException("Admin required")


def test_guard() -> None:
    factory = RequestFactory()
    with pytest.raises(PermissionDeniedException):
        denied = factory.get("/admin", user={"role": "viewer"})
        requires_admin(denied, denied.route_handler)
    allowed = factory.get("/admin", user={"role": "admin"})
    requires_admin(allowed, allowed.route_handler)
```

## Sessions, WebSockets, SSE, Channels, and Subprocess Clients

- **Sessions**: pass the same `session_config` (`ServerSideSessionConfig` or `CookieBackendConfig`) to both `middleware=[session_config.middleware]` and `AsyncTestClient(..., session_config=session_config)` before calling `set_session_data` / `get_session_data`.
- **WebSockets**: `await client.websocket_connect("/ws")` returns a **sync** context manager `WebSocketTestSession` (`send_text`/`bytes`/`json`/`msgpack`, `receive_text`/`bytes`/`json`/`msgpack`, `close`; server close raises `WebSocketDisconnect`).
- **SSE**: `async with client.stream("GET", "/sse") as resp:` and `[line async for line in resp.aiter_lines() if line]`.
- **Channels**: use `ChannelsPlugin(backend=MemoryChannelsBackend(), ...)` inside `async with AsyncTestClient(app=app)` so backend lifespan starts.
- **Bodies / HTMX**: `json=`, `data=`, `files=`, `content=b"..."`, `headers={"HX-Request": "true"}`.
- **Subprocess**: `async with subprocess_async_client(workdir=tmp_path, app="main:app") as client:` (or `subprocess_sync_client`) boots `litestar --app <app> run`.

```python
import pytest
from litestar import Request, get, websocket_listener
from litestar.middleware.session.server_side import ServerSideSessionConfig
from litestar.testing import create_async_test_client


@get("/profile")
async def get_profile(request: Request) -> dict[str, str]:
    return {"user": request.session.get("user", "anonymous")}


@websocket_listener("/ws")
async def echo_ws(data: str) -> str:
    return f"ack:{data}"


@pytest.mark.anyio
async def test_session_and_ws() -> None:
    session_config = ServerSideSessionConfig()
    async with create_async_test_client(
        route_handlers=[get_profile, echo_ws],
        middleware=[session_config.middleware],
        session_config=session_config,
    ) as client:
        await client.set_session_data({"user": "alice"})
        assert (await client.get("/profile")).json() == {"user": "alice"}
        assert await client.get_session_data() == {"user": "alice"}
        with await client.websocket_connect("/ws") as ws:
            ws.send_text("ping")
            assert ws.receive_text() == "ack:ping"
```

## Isolation, Event Loops, and Common Traps

1. **`BlockingPortal` pool teardown**: `AsyncTestClient` runs ASGI lifespans on a worker-thread event loop. Close DB/Channels pools opened in lifespan inside `finally:` (checking if pre-bound) and in async generator providers to avoid `TooManyConnectionsError`.
2. **Cross-loop `ContextVar` hangs**: `BlockingPortal` copies main-loop `ContextVar`s into its thread. Re-bind request/worker `ContextVar`s to `scope["app"].state.dishka_container` in middleware when combining Dishka with inline background tasks.
3. **Two-event-loop `request.getfixturevalue`**: calling `request.getfixturevalue(...)` for an uninitialized session async fixture inside an `async def` fixture raises `RuntimeError: Runner.run() cannot be called from a running event loop`. Resolve it in a **sync intermediate fixture** first.
4. **Dishka `FromDishka[T]` default trap**: `svc: FromDishka[Svc] | None = None` breaks `get_origin(hint) is Annotated` and exposes an OpenAPI query param; use `svc: FromDishka[Svc] = cast("Any", None)` for direct `.fn(...)` calls.
5. **`DishkaRouter` mutation**: `DishkaRouter.register` and `setup_dishka` wrap `Controller.get_route_handlers` in place; wire `setup_dishka(test_container, app)` or restore `get_route_handlers` via `monkeypatch.setattr` in isolated controller tests.
6. **`LoggingConfig.configure` capture crash**: patch `LoggingConfig.configure` in `pytest_configure` to return `logging.getLogger` (with `config.add_cleanup(monkeypatch.undo)`) so `dictConfig` does not bind a queue listener to a closed captured `sys.stdout`. Use `structlog.testing.capture_logs()` for `structlog`.
7. **MyPyC driver spying**: compiled drivers (`sqlspec`) have read-only method descriptors; wrap in a delegating `__getattr__` proxy (or subclass `AsyncDriverAdapterBase` when `isinstance` checks apply).
8. **Warnings & parametrization**: set `filterwarnings = ["error::RuntimeWarning"]`, use `@pytest.mark.parametrize` over loops, and keep `pytest-databases` fixtures out of unconditional `autouse=True` fixtures.
