# Integrations

- [Select or auto-detect integrations](#select-or-auto-detect-integrations)
- [Custom integrations](#custom-integrations)
- [AutowireLoader](#autowireloader)
- [Router classes and Dishka](#router-classes-and-dishka)
- [Plugin ordering and DI co-location](#plugin-ordering-and-di-co-location)
- [Dishka controller gotchas](#dishka-controller-gotchas)
- [Litestar Queues](#litestar-queues)

Integrations run after controller and listener discovery and before registration on `AppConfig`. Controllers or listeners added to `AutowireContext` by an integration are registered even when `discover_controllers=False` or `discover_listeners=False`.

## Select or auto-detect integrations

`AutowireConfig.detect_integrations` defaults to `True`, calling `litestar_autowire.integrations.detect_integrations(context)` after explicit integrations (skipping built-ins already listed in `config.integrations`):

- **`DishkaIntegration.detect(context)`**: returns `False` when `context.router_class is not None` or `"dishka" not in sys.modules`. Inspects raw `fn.__annotations__` only (never imports Dishka), skips handlers with `__dishka_injected__`, and matches `"FromDishka"` / `"FromComponent"` strings or `Annotated[...]` metadata from `dishka*` modules.
- **`QueuesIntegration.detect(context)`**: returns `False` when `domain_packages` or `task_modules` is empty or a root fails to resolve. Checks `context.app_config.plugins` for any plugin whose MRO contains `"QueuePlugin"` from `litestar_queues*` regardless of plugin order.

Set `detect_integrations=False` to disable auto-detection. Detected integrations appear in the deferred startup log (`log_discovered=True`).

`AutowireConfig.integrations` accepts `"dishka"` (`DishkaIntegration`), `"queues"` (`QueuesIntegration`), a single `AutowireIntegration` object, or an iterable mixing them. There is no `LitestarQueuesIntegration` or `SAQIntegration`; use `"queues"` for `litestar-queues` and `AutowireLoader` for SAQ or custom registries. Passing the retired `extensions=...` argument raises `TypeError`.

## Custom integrations

Implement a non-empty string `name` (not colliding with `"dishka"` or `"queues"`) and `on_autowire(context)`:

```python
from litestar_autowire import AutowireContext


class AuditIntegration:
    name = "audit"

    def on_autowire(self, context: AutowireContext) -> None:
        context.app_config.state["autowire_domains"] = context.feature_packages
```

`AutowireContext` fields:

| Field | Meaning |
| --- | --- |
| `app_config` | Mutable Litestar `AppConfig` |
| `config` | Normalized `AutowireConfig` |
| `feature_packages` | Configured roots and selected direct children |
| `controllers` | Discovered controller classes |
| `listeners` | Discovered `EventListener` objects |
| `router_class` | Configured or integration-selected router class |
| `task_names` | Task names reported by Queues |
| `loaded_task_count` | Integer count reported by loader integrations |

`context.task_count` combines unique queue task names and loader counts. `context.record_task_count(count)` rejects `bool` and non-`int` values with `TypeError`, and negative counts with `ValueError`. Malformed integrations raise `TypeError`; duplicate or reserved names raise `ValueError`.

## AutowireLoader

Use `AutowireLoader` when an existing registry accepts dotted module paths:

```python
from litestar_autowire import AutowireConfig, AutowireLoader

config = AutowireConfig(
    domain_packages=["my_app.domains"],
    integrations=[
        AutowireLoader(
            name="notification_handlers",
            modules=["handlers"],
            loader="my_app.registry:load_handlers",
        )
    ],
)
```

The loader runs once per existing `<feature_package>.<module>` target. `loader` accepts a callable or a dotted string resolved by `resolve_dotted_callable` (`pkg.module:callable` preferred; `pkg.module.callable` also accepted). Absent target modules are skipped; missing dependencies inside existing targets re-raise. Integer returns add to `loaded_task_count`; `bool` is ignored.

Validation errors:

- Blank `name`, blank string `loader`, malformed/relative dotted path (e.g. `.mod:fn`), missing module/attribute, or negative count -> `ValueError`.
- Non-callable non-`str` `loader` or resolved non-callable attribute -> `TypeError`.

## Router classes and Dishka

When `router_class=None` and `before_request` or `after_response` is set, Autowire wraps discovered controllers in `litestar.Router` (or `DishkaRouter` if Dishka is enabled or detected first). With at least one controller, Autowire calls:

```python
router_class(
    path="/",
    route_handlers=controllers,
    before_request=config.before_request,
    after_response=config.after_response,
)
```

If no controllers are discovered, `AutowirePlugin` logs a warning and skips router instantiation.

Install `litestar-autowire[dishka]` when using Dishka. `DishkaIntegration` selects `dishka.integrations.litestar.DishkaRouter` only when `router_class` is `None` and always preserves an explicit `router_class` (subclass `DishkaRouter` to combine custom router defaults with Dishka). It does not create containers or call `setup_dishka()`. A missing Dishka extra raises `RuntimeError`.

## Plugin ordering and DI co-location

- **Register `AutowirePlugin` before `SecurityPlugin`**: `SecurityPlugin` compiles route auth policies and exclusions during `on_app_init`, so controllers must already be attached to `AppConfig.route_handlers`.
- **Co-locate `FromDishka` and `NamedDependency`**: `DishkaRouter` extracts only `FromDishka[T]` parameters and leaves `NamedDependency[T]` (such as `CurrentUser[User]`, `Principal`, or Litestar `Provide` dependencies) for Litestar DI.

```python
from dishka.integrations.litestar import FromDishka
from litestar import Controller, get
from litestar.di import NamedDependency


class AccountController(Controller):
    path = "/accounts"

    @get("/me")
    async def me(
        self,
        accounts: FromDishka[AccountService],
        current_user: NamedDependency[User],
    ) -> UserProfile:
        return await accounts.profile_for(current_user.id)
```

## Dishka controller gotchas

- **`from __future__ import annotations`**: `DishkaRouter.register` calls `typing.get_type_hints(func)` at startup. Keep `FromDishka[ServiceType]`, `ServiceType`, `Request`, and DTOs in module globals (`# noqa: TC001, TC002`, or Ruff `per-file-ignores` for `controllers.py`); moving them into `if TYPE_CHECKING:` raises `NameError` in `on_app_init`.
- **In-place `Controller.get_route_handlers` mutation**: `DishkaRouter.register` assigns a wrapped `get_route_handlers` directly on each `Controller` subclass. Reusing that class in a test without `setup_dishka` raises `AttributeError: 'State' object has no attribute 'dishka_container'`. See [Testing](testing.md).

## Litestar Queues

Install `litestar-autowire[queues]` when using `litestar-queues`:

```python
from litestar_autowire import AutowireConfig

config = AutowireConfig(
    domain_packages=["my_app.domains"],
    integrations=["queues"],
    task_modules=["jobs", "scheduled"],
    force_reload_tasks=False,
)
```

Unfiltered roots call `litestar_queues.discover_tasks(package_name, subpackage=module_name, force_reload=force_reload_tasks)`. Filtered roots pass `context.feature_packages` into `discover_queue_tasks(..., include_features=context.feature_packages)` without re-evaluating `feature_filter`, calling `litestar_queues.load_task_modules` and `litestar_queues.get_task_registry`.

The integration only imports task modules and records task names; configure `QueuePlugin`, storage, workers, and schedules separately (see the `litestar-queues` skill). Missing extras or missing required `litestar_queues` helpers raise `RuntimeError`.

For Litestar DI and Dishka container setup, see the `litestar` skill.

## Related references

- [Discovery](discovery.md)
- [Testing](testing.md)
- [Skill overview](../SKILL.md)
