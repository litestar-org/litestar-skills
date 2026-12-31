---
name: litestar-autowire
description: "Discover Litestar controllers, listeners, and queue tasks from domain packages with feature filtering. Use when configuring AutowirePlugin, AutowireConfig, or AutowireLoader. Don't use for manual Router wiring."
license: MIT
user-invocable: false
disable-slash-command: true
---

# litestar-autowire

`litestar-autowire` discovers Litestar `Controller` subclasses and `EventListener` instances from dotted domain packages, filters features before import, and runs explicit or auto-detected integrations.

## Rules

- Configure importable dotted package roots in `domain_packages`; keep manual `Router` wiring for small or explicitly composed apps.
- Import public symbols from `litestar_autowire`; import `detect_integrations` and `resolve_dotted_callable` from `litestar_autowire.integrations`.
- Register `AutowirePlugin` (an `InitPlugin`) **before** `SecurityPlugin` or any plugin inspecting `app_config.route_handlers` in `on_app_init`, so discovered controllers receive auth policies and exclusions.
- Filter features before import with `include_features`, `exclude_features`, or `feature_filter` (`FeatureFilter = Callable[[str], bool]`), never by skipping routes after import. `exclude_features` wins over allowlists and predicates.
- Reuse `config.resolve_feature_packages()` and `config.load_queue_tasks()` in worker and CLI entry points so they share the same pre-import filter rules as the web app.
- Keep `detect_integrations=True` (default) to auto-detect `"dishka"` and `"queues"`, or pass explicit `integrations` to control order and add custom `AutowireIntegration` / `AutowireLoader` instances. Set `detect_integrations=False` to opt out; configure Dishka containers and queue plugins separately.
- When `from __future__ import annotations` is active in controller modules, keep `FromDishka`, `NamedDependency`, injected services, `Request`, and DTOs in module globals (`# noqa: TC001, TC002`) because `DishkaRouter.register` runs `typing.get_type_hints()` at startup.
- Do not rely on Autowire for recursive domain discovery or standalone route functions; it inspects each root and its direct child packages, registering only `Controller` subclasses defined directly in inspected modules and decorated `EventListener` instances (`fn is not None`).
- Do not catch `ImportError` / `ModuleNotFoundError` broadly around app construction; absent optional target modules are skipped, while missing dependencies inside existing modules must fail startup.
- Do not expect `"dishka"` to overwrite an explicit `router_class`; `DishkaIntegration` preserves it and selects `DishkaRouter` only when `router_class=None`.
- Do not name custom integrations `"dishka"` or `"queues"`; built-in name collisions raise `ValueError`.
- Call `clear_autowire_cache()` around tests that create, replace, or remove dynamic modules, and restore `Controller.get_route_handlers` when reusing a Dishka-registered controller across tests.

## Install & Key Options

```bash
pip install "litestar-autowire>=0.3.0"
pip install "litestar-autowire[dishka]>=0.3.0"
pip install "litestar-autowire[queues]>=0.3.0"
```

Key keyword-only `AutowireConfig` defaults:

- `domain_packages=()` (`str | Iterable[str]`), `include_features=None`, `exclude_features=()`, `feature_filter=None`
- `integrations=()`, `detect_integrations=True`, `force_reload_tasks=False`, `log_discovered=True`
- `discover_controllers=True`, `discover_listeners=True`
- `controller_modules=("controllers", "routes", "controller", "route")`, `listener_modules=("events", "listeners")`, `task_modules=("jobs",)`
- `router_class=None`, `before_request=None`, `after_response=None` (setting either hook with `router_class=None` wraps controllers in `Router`, or `DishkaRouter` when Dishka is enabled/detected)

## Example

```python
from dishka.integrations.litestar import FromDishka
from litestar import Controller, Litestar, get
from litestar.di import NamedDependency
from litestar_autowire import AutowireConfig, AutowirePlugin


class AccountController(Controller):
    path = "/accounts"

    @get("/me")
    async def me(
        self,
        accounts: FromDishka[AccountService],
        current_user: NamedDependency[User],
    ) -> dict[str, str]:
        return await accounts.summary(current_user.id)


app = Litestar(
    plugins=[
        AutowirePlugin(
            AutowireConfig(
                domain_packages=["my_app.domains"],
                include_features=["accounts"],
                integrations=["dishka"],
            )
        )
    ],
)
```

For manual routers, plugin lifecycle, or Dishka container wiring, see the `litestar` skill. For queue workers and task registration, see `litestar-queues`.

## References

| File | Read when |
| --- | --- |
| [Discovery](references/discovery.md) | Checking package traversal, PEP 420 namespaces, pre-import feature filtering, worker helpers, caches, or import-error rules |
| [Integrations](references/integrations.md) | Configuring `detect_integrations`, custom `AutowireIntegration`, `AutowireLoader`, `resolve_dotted_callable`, router wrapping, Dishka + `NamedDependency`, or Queues |
| [Testing](references/testing.md) | Isolating discovery caches, testing feature filters, restoring `get_route_handlers`, or stubbing optional extras |
