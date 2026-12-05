---
name: litestar-autowire
description: "Use when working with litestar_autowire, AutowirePlugin, AutowireConfig, domain_packages, AutowireIntegration, AutowireLoader, or clear_autowire_cache. Not for manual Router composition — use explicit routes."
---

# litestar-autowire

`litestar-autowire` 0.2.0 discovers Litestar controllers and event listeners
from domain packages and runs optional integration loaders. Use it when domain
packages follow consistent module conventions; keep manual `Router` wiring for
small or explicitly composed apps.

## Code Style Rules

- Configure importable dotted package roots in `domain_packages` and import public APIs from `litestar_autowire`.
- Register `AutowirePlugin` **before** `SecurityPlugin` so `SecurityPlugin` compiles all discovered controller routes.
- Keep controllers (`controllers`, `routes`, `controller`, `route`), listeners (`events`, `listeners`), and tasks (`jobs`) inside their owning domain package; handlers performing I/O stay async.
- Configure loaders via `integrations` (`"dishka"`, `"queues"`, `AutowireLoader`, or `AutowireIntegration`); configure Dishka containers and queue plugins separately.
- When controller modules enable `from __future__ import annotations`, keep runtime-inspected imports (`FromDishka`, `NamedDependency`, `Request`, injected services, DTOs) at module top-level with `# noqa: TC001, TC002` (or Ruff `per-file-ignores`) — `DishkaRouter.register` calls `typing.get_type_hints()` at startup. See [Integrations](references/integrations.md).
- Call `clear_autowire_cache()` when tests create, replace, or remove modules.

## Quick Reference

### Install & Domain Layout

```bash
pip install litestar-autowire==0.2.0
pip install "litestar-autowire[dishka]==0.2.0"
pip install "litestar-autowire[queues]==0.2.0"
```

```text
my_app/domains/
├── accounts/{controllers.py,events.py,jobs.py}
└── billing/routes.py
```

Both regular packages and PEP 420 namespace packages are supported across the root and direct child packages. See [Discovery](references/discovery.md).

### App Setup & `AutowireConfig`

```python
from litestar import Litestar, Router
from litestar_autowire import AutowireConfig, AutowireLoader, AutowirePlugin

autowire = AutowirePlugin(
    AutowireConfig(
        domain_packages=["my_app.domains"],
        router_class=Router,
        before_request=set_request_context,
        after_response=record_response,
        integrations=[
            "queues",
            AutowireLoader(name="webhooks", modules="webhooks", loader="my_app.hooks:register"),
        ],
    ),
)

app = Litestar(plugins=[autowire])
```

`resolve_dotted_callable` resolves both `pkg.module:callable` and `pkg.module.callable` forms (prefer `:`). Combining `router_class` with `integrations=["queues"]` or `integrations=["dishka", AutowireLoader(...)]` wraps discovered controllers in `router_class(path="/", route_handlers=..., before_request=..., after_response=...)`; `DishkaIntegration` preserves a custom `router_class` and only defaults to `DishkaRouter` when `router_class=None`.

`AutowireConfig` keyword-only fields:

| Field | Default | Contract |
| --- | --- | --- |
| `domain_packages` | `()` | `str \| Iterable[str]` -> `tuple[str, ...]` |
| `integrations` | `()` | `"dishka"`, `"queues"`, or `AutowireIntegration` objects (`config.integration_enabled(name)`) |
| `discover_controllers` | `True` | Register discovered `Controller` subclasses |
| `discover_listeners` | `True` | Register discovered `EventListener` instances |
| `controller_modules` | `("controllers", "routes", "controller", "route")` | `str \| Iterable[str]` -> `tuple[str, ...]` |
| `listener_modules` | `("events", "listeners")` | `str \| Iterable[str]` -> `tuple[str, ...]` |
| `task_modules` | `("jobs",)` | `str \| Iterable[str]` -> `tuple[str, ...]` (enabled by `"queues"`) |
| `router_class` | `None` | Optional router wrapper (`litestar.Router` or compatible type) |
| `before_request` / `after_response` | `None` | Hooks attached to the wrapper router |
| `force_reload_tasks` | `False` | Passed to `litestar_queues.discover_tasks(force_reload=...)` |
| `log_discovered` | `True` | Defer discovery summary logs to startup hook |

On Dishka-autowired controllers, `FromDishka[T]` and `NamedDependency[T]` (such as `CurrentUser[User]`) co-locate cleanly: `DishkaRouter` extracts `FromDishka[...]` parameters and leaves `NamedDependency[...]` for Litestar DI.

<workflow>

## Workflow

1. Confirm domain packages are importable dotted roots following consistent module conventions.
2. Register `AutowirePlugin(AutowireConfig(...))` **before** `SecurityPlugin` in `Litestar(plugins=[...])`.
3. Enable only integrations already used by the project (`"dishka"`, `"queues"`, `AutowireLoader`).
4. Configure Dishka containers and queue plugins independently in their own modules.
5. Isolate dynamic-package tests with `clear_autowire_cache()`. See [Testing](references/testing.md).

</workflow>

<guardrails>

## Guardrails

- **Do not describe Autowire as recursive domain discovery.** It inspects the configured root and direct feature children; target component packages may themselves contain leaf modules.
- **Do not claim arbitrary function handler discovery.** Autowire registers `Controller` subclasses and `EventListener` instances defined directly in inspected modules.
- **Do not invent unlisted symbols or wrapper types.** Stick strictly to the public `litestar_autowire` exports (`AutowirePlugin`, `AutowireConfig`, `AutowireContext`, `AutowireIntegration`, `AutowireLoader`, `DishkaIntegration`, `QueuesIntegration`, `clear_autowire_cache`, `discover_*`, `find_*`); use `AutowireLoader` for custom task/handler registries (such as SAQ).
- **Do not imply `queues` is enabled by default or suppress dependency `ImportError`s.** Only absent target modules/packages are skipped; missing nested imports must propagate.
- **Do not expect `"dishka"` to overwrite an explicit `router_class`.** `DishkaIntegration` preserves a user-supplied `router_class`.
- **Do not reuse a Dishka-registered `Controller` class across unit tests without restoring `get_route_handlers` or calling `setup_dishka`.** `DishkaRouter.register` mutates `ControllerSubclass.get_route_handlers` in-place.
- **Do not name custom integrations `"dishka"` or `"queues"`.** Built-in name collisions fail validation.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] `domain_packages` contains importable dotted roots matching the source layout, with `Controller` classes defined (not re-exported) in component modules.
- [ ] `AutowirePlugin` is registered **before** `SecurityPlugin`.
- [ ] Queue discovery is enabled only when `litestar-queues` is installed and `"queues"` is selected.
- [ ] Controllers using `FromDishka[...]` under `from __future__ import annotations` keep injected types in module globals (`# noqa: TC001, TC002`).
- [ ] Tests call `clear_autowire_cache()` around dynamic module changes and restore `Controller.get_route_handlers` when reusing controllers with Dishka.

</validation>

<example>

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
                integrations=["dishka"],
            )
        )
    ],
)
```

</example>

## References Index

- [Discovery](references/discovery.md) — package traversal, PEP 420 behavior, component selection, caches, import failures
- [Integrations](references/integrations.md) — custom integrations, `AutowireLoader`, `resolve_dotted_callable`, router selection, Dishka + `NamedDependency`, Queues
- [Testing](references/testing.md) — cache isolation, `get_route_handlers` restoration, package-discovery tests
- [Litestar Routing](../litestar/references/handlers.md) — controller and manual router composition
- [Litestar Plugins](../litestar/references/plugins.md) — plugin ordering and lifecycle
- [Litestar DI](../litestar/references/di-and-dishka.md) — `Provide()` and Dishka selection

## Official References

- <https://github.com/cofin/litestar-autowire/releases/tag/v0.2.0>
- <https://github.com/cofin/litestar-autowire/tree/v0.2.0/litestar_autowire>
- <https://github.com/cofin/litestar-autowire/blob/v0.2.0/tests/unit/test_autowire_plugin.py>

## Shared Styleguide Baseline

- [General](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
- [Testing](../litestar-styleguide/references/testing.md)
