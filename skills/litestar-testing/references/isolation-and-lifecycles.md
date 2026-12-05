# Test Isolation, Event-Loop Lifecycles, & DI Gotchas

Production-proven isolation patterns for multi-file Litestar test suites using `AsyncTestClient`, Dishka, `pytest-xdist`, `LoggingConfig`, and compiled (`mypyc`) drivers.

## `AsyncTestClient` `BlockingPortal` Pool Teardown & `ContextVar` Isolation

`AsyncTestClient` executes the ASGI lifespan and request handlers inside an AnyIO `BlockingPortal` worker thread running a **separate event loop** from the main pytest loop. Two failure modes appear in multi-file integration suites:

1. **Leaked portal-created DB or Channels pools (`TooManyConnectionsError`)**: When a DB or Channels config lazily opens a pool during lifespan (e.g., `provide_close_pool=False` or a separate `AsyncpgConfig` for `ChannelsPlugin`), resetting global config objects before teardown leaves the portal-thread pool open. Always close portal-created pools inside the app lifespan `finally:` block (checking whether the pool was pre-bound before lifespan entry) and inside async DI generator providers' `finally:` blocks.
2. **Cross-loop `ContextVar` pool corruption (`TimeoutError` hangs)**: `BlockingPortal` copies `ContextVar` values from the main pytest event loop into its worker thread. If a test harness sets a worker-container `ContextVar` pointing to a main-loop session pool before entering `AsyncTestClient`, any inline (`immediate`) background task triggered during an HTTP request acquires connections from the main-loop pool inside the portal loop, corrupting `asyncpg.Pool._holders`. Always re-bind the request/worker `ContextVar` to `scope["app"].state.dishka_container` inside your ASGI request-container middleware for the duration of every HTTP and WebSocket request.

## Two-Event-Loop `request.getfixturevalue` Sync Wrapper

Calling `request.getfixturevalue("session_db_pool")` inside an `async def` function-scoped fixture fails when `session_db_pool` is an uninitialized session-scoped async fixture wrapped synchronously via `Runner.run()`, raising `RuntimeError: Runner.run() cannot be called from a running event loop`.

Resolve optional heavy async fixtures in a **synchronous intermediate fixture** before the async fixture coroutine starts:

```python
import pytest


@pytest.fixture
def _optional_db_pool(request: pytest.FixtureRequest) -> object | None:
    if "session_db_pool" not in request.fixturenames:
        return None
    return request.getfixturevalue("session_db_pool")


@pytest.fixture
async def clean_state(_optional_db_pool: object | None) -> None:
    if _optional_db_pool is None:
        return
    await truncate_tables(_optional_db_pool)
```

This keeps unit-only runs free of container startup while remaining safe under session-scoped async loops.

## Dishka `Inject[T]` Optional Default Gotcha

`Inject[T]` (`Annotated[T, FromDishka()]`) is detected by Dishka via `typing.get_origin(hint) is Annotated`. Writing `service: Inject[UserService] | None = None` turns the outer origin into `types.UnionType`, causing Dishka to skip HTTP injection and exposing `service` as an OpenAPI query parameter.

To allow direct `.fn(...)` unit calls to omit injected parameters while keeping runtime HTTP injection intact, keep the `Annotated` outer type and cast the default:

```python
from typing import Any, cast

from dishka.integrations.litestar import FromDishka
from litestar import get


@get("/items")
async def list_items(
    service: FromDishka[ItemService] = cast("Any", None),
) -> list[Item]:
    return await service.list_all()
```

## `DishkaRouter` / `setup_dishka` Class Mutation Isolation

`DishkaRouter.register` and `setup_dishka(container, app)` wrap `ControllerSubclass.get_route_handlers` / handler `.fn` in place on the controller class. If an earlier test creates the full application, a later isolated `Litestar(route_handlers=[MyController])` unit test without Dishka fails with `AttributeError: 'State' object has no attribute 'dishka_container'`.

Either wire `setup_dishka(test_container, app)` in isolated controller tests or snapshot and restore `Controller.get_route_handlers` with `monkeypatch.setattr`. See also [litestar-autowire testing](../../litestar-autowire/references/testing.md).

## `LoggingConfig.configure` & `pytest` Capture Isolation

Constructing `Litestar(...)` invokes `LoggingConfig.configure()`, which runs `logging.config.dictConfig(...)` against the root logger and binds a background `LoggingQueueListener` thread to the active test's temporary captured `sys.stdout`. Later tests can hit `ValueError: I/O operation on closed file` or lose `caplog` records.

In test `conftest.py` (`pytest_configure` or app factory):

```python
import logging
import pytest
from litestar.logging import LoggingConfig


def pytest_configure(config: pytest.Config) -> None:
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(LoggingConfig, "configure", lambda _self: logging.getLogger)
    config.add_cleanup(monkeypatch.undo)
```

For `structlog` assertions, use `structlog.testing.capture_logs()` rather than reading `sys.stdout`.

## Spying on MyPyC-Compiled Drivers

Compiled drivers (`sqlspec` C-extension adapters) expose read-only method descriptors (`AttributeError` on `monkeypatch.setattr(driver, "execute", ...)`). Wrap the real driver in a thin delegating proxy to record calls while executing real SQL:

```python
from typing import Any, cast


class SpyDriverProxy:
    def __init__(self, driver: Any) -> None:
        self._driver = driver
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._driver, name)

    def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(str(statement))
        return self._driver.execute(statement, *args, **kwargs)
```

Pass `cast("Any", SpyDriverProxy(real_driver))` into the service under test. When a compiled service enforces `isinstance(driver, AsyncDriverAdapterBase)`, subclass `AsyncDriverAdapterBase` directly and forward public methods to the underlying real driver or fake.
