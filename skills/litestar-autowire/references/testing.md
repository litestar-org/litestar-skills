# Testing

- [Clear caches](#clear-caches)
- [Test controller registration](#test-controller-registration)
- [Test listeners](#test-listeners)
- [Test custom integrations and loaders](#test-custom-integrations-and-loaders)
- [Test import errors](#test-import-errors)
- [Test feature filtering and worker helpers](#test-feature-filtering-and-worker-helpers)
- [Test optional integrations](#test-optional-integrations)

Test Autowire through a real `Litestar` app for registration behavior, and call the public `discover_*` / `find_*` functions directly to isolate traversal or import failures.

## Clear caches

Discovery caches successful imports and missing optional modules. Clear caches around tests that create temporary packages, and delete temporary package names from `sys.modules` before recreating them:

```python
from collections.abc import Iterator

import pytest
from litestar_autowire import clear_autowire_cache


@pytest.fixture(autouse=True)
def isolate_autowire_cache() -> Iterator[None]:
    clear_autowire_cache()
    yield
    clear_autowire_cache()
```

## Test controller registration

Create a domain package under `tmp_path` without `__init__.py` to exercise PEP 420 discovery (add `__init__.py` to test regular packages):

```python
import sys
from pathlib import Path

import pytest
from litestar import Litestar
from litestar.testing import TestClient
from litestar_autowire import AutowireConfig, AutowirePlugin


def test_discovers_controller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    controller_file = tmp_path / "sample_app" / "domains" / "accounts" / "controllers.py"
    controller_file.parent.mkdir(parents=True)
    controller_file.write_text(
        """
from litestar import Controller, get


class AccountController(Controller):
    path = "/accounts"

    @get()
    async def list_accounts(self) -> dict[str, str]:
        return {"status": "ok"}
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])

    app = Litestar(
        plugins=[AutowirePlugin(AutowireConfig(domain_packages=["sample_app.domains"]))],
    )
    with TestClient(app=app) as client:
        assert client.get("/accounts").status_code == 200
```

## Test listeners

Place a `@listener(...)` in `events.py` or `listeners.py`, build the app with `discover_controllers=False`, and assert on `app.event_emitter.listeners`.

## Test custom integrations and loaders

Pass a small concrete integration object (do not mock `AutowireIntegration`) to exercise runtime protocol validation and ordering together:

```python
from litestar_autowire import AutowireContext


class MarkerIntegration:
    name = "marker"

    def on_autowire(self, context: AutowireContext) -> None:
        context.app_config.state["autowire_marker"] = True
```

For `AutowireLoader`, test callable and `"pkg.module:callable"` forms separately and assert which module paths were passed. Return an `int` only when asserting `context.task_count` (`bool` returns are ignored).

## Test import errors

Cover both boundaries:

1. A nonexistent configured package or optional module returns no component.
2. An existing module importing a unique missing dependency raises `ModuleNotFoundError` with `exc_info.value.name` equal to that dependency.

## Test feature filtering and worker helpers

Put a raising statement or invalid import in an excluded sibling package and assert it never enters `sys.modules`:

```python
from litestar_autowire import AutowireConfig

config = AutowireConfig(
    domain_packages=["sample_app.domains"],
    include_features=["accounts"],
    exclude_features=["legacy"],
)
assert config.resolve_feature_packages() == ("sample_app.domains.accounts",)
```

Test `config.load_queue_tasks()` for worker/CLI parity, and test `detect_integrations=True` vs `False` with a Dishka controller or `QueuePlugin` registered on `Litestar(plugins=[...])`.

## Test optional integrations

- **Dishka**: because `DishkaRouter.register` mutates `Controller.get_route_handlers` in-place (see [Integrations](integrations.md#dishka-controller-gotchas)), restore it with `monkeypatch.setattr(MyController, "get_route_handlers", MyController.get_route_handlers)` before constructing the Dishka app, call `setup_dishka(container, app)`, or generate isolated modules under `tmp_path`. Keep injected types in module globals (`# noqa: TC001, TC002`).
- **Queues**: for unfiltered roots, monkeypatch `litestar_queues.discover_tasks`; for filtered roots, stub both `litestar_queues.load_task_modules` and `litestar_queues.get_task_registry`.
- **Missing extras**: remove only the top-level optional package and assert `RuntimeError`.
- **Nested dependency failures**: raise `ModuleNotFoundError` for a nested import and assert it propagates unchanged.

## Related references

- [Discovery](discovery.md)
- [Integrations](integrations.md)
- [Skill overview](../SKILL.md)
