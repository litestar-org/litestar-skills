---
name: litestar-autowire
description: "Use when working with litestar_autowire, AutowirePlugin, AutowireConfig, domain_packages, include_features, exclude_features, feature_filter, FeatureFilter, detect_integrations, AutowireIntegration, AutowireLoader, or clear_autowire_cache. Not for manual Router composition — use explicit routes."
---

# litestar-autowire

`litestar-autowire` 0.3.0 discovers Litestar controllers and event listeners
from domain packages, filters feature packages before import, and runs
explicit or auto-detected integration loaders. Use it when domain packages
follow consistent module conventions; keep manual `Router` wiring for small
or explicitly composed apps.

## Code Style Rules

- Configure importable dotted package roots in `domain_packages` and import public APIs from `litestar_autowire` (`detect_integrations` lives in `litestar_autowire.integrations`).
- Register `AutowirePlugin` (a `litestar.plugins.base.InitPlugin` subclass) **before** `SecurityPlugin` or any plugin that inspects `app_config.route_handlers` during `on_app_init`.
- Keep controllers (`controllers`, `routes`, `controller`, `route`), listeners (`events`, `listeners`), and tasks (`jobs`) inside their owning domain package; handlers performing I/O stay async.
- Filter feature packages before import with `include_features`, `exclude_features`, or `feature_filter` (`FeatureFilter`) rather than skipping routes after import; reuse `config.resolve_feature_packages()` and `config.load_queue_tasks()` in worker and CLI entry points.
- Rely on `detect_integrations=True` (default) for automatic `"dishka"` and `"queues"` wiring, or pass explicit `integrations` (`"dishka"`, `"queues"`, `AutowireLoader`, or `AutowireIntegration`) to override order or add custom loaders; set `detect_integrations=False` to disable auto-detection. Configure Dishka containers and queue plugins separately.
- When controller modules enable `from __future__ import annotations`, keep runtime-inspected imports (`FromDishka`, `NamedDependency`, `Request`, injected services, DTOs) at module top-level with `# noqa: TC001, TC002` (or Ruff `per-file-ignores`) because `DishkaRouter.register` calls `typing.get_type_hints()` at startup. See [Integrations](references/integrations.md).
- Call `clear_autowire_cache()` when tests create, replace, or remove modules.

## Quick Reference

### Install & Domain Layout

```bash
pip install "litestar-autowire>=0.3.0"
pip install "litestar-autowire[dishka]>=0.3.0"
pip install "litestar-autowire[queues]>=0.3.0"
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

`resolve_dotted_callable` resolves both `pkg.module:callable` and `pkg.module.callable` forms (prefer `:`; relative paths like `.mod:fn` raise `ValueError`). Setting `before_request` or `after_response` with `router_class=None` automatically wraps discovered controllers in `litestar.Router` (or `DishkaRouter` when Dishka is enabled/detected); `DishkaIntegration` always preserves an explicit `router_class`.

`AutowireConfig` keyword-only fields:

| Field | Default | Contract |
| --- | --- | --- |
| `domain_packages` | `()` | `str \| Iterable[str]` -> `tuple[str, ...]` |
| `include_features` | `None` | Optional allowlist of feature package names applied before import (omits root unless listed) |
| `exclude_features` | `()` | Denylist of feature package names applied before import (takes precedence over `include_features` and `feature_filter`) |
| `feature_filter` | `None` | Optional `FeatureFilter` (`Callable[[str], bool]`) predicate evaluated before import (memoized per `on_app_init`) |
| `integrations` | `()` | `"dishka"`, `"queues"`, or `AutowireIntegration` objects (`config.integration_enabled(name)`) |
| `detect_integrations` | `True` | Auto-detect `"dishka"` (raw `__annotations__` for `FromDishka`/`FromComponent`) and `"queues"` (`QueuePlugin` in `app_config.plugins`) |
| `discover_controllers` | `True` | Register discovered `Controller` subclasses |
| `discover_listeners` | `True` | Register discovered `EventListener` instances |
| `controller_modules` | `("controllers", "routes", "controller", "route")` | `str \| Iterable[str]` -> `tuple[str, ...]` |
| `listener_modules` | `("events", "listeners")` | `str \| Iterable[str]` -> `tuple[str, ...]` |
| `task_modules` | `("jobs",)` | `str \| Iterable[str]` -> `tuple[str, ...]` (enabled by `"queues"`) |
| `router_class` | `None` | Optional router wrapper (`litestar.Router` or compatible type; auto-selects `Router` when `before_request`/`after_response` is set) |
| `before_request` / `after_response` | `None` | Hooks attached to the wrapper router |
| `force_reload_tasks` | `False` | Passed to `litestar_queues.discover_tasks(force_reload=...)` |
| `log_discovered` | `True` | Defer discovery summary logs (including detected integrations) to startup hook |

Worker and CLI processes share the same filtering rules via `config.resolve_feature_packages()` and `config.load_queue_tasks()`. On Dishka-autowired controllers, `FromDishka[T]` and `NamedDependency[T]` (such as `CurrentUser[User]`) co-locate cleanly: `DishkaRouter` extracts `FromDishka[...]` parameters and leaves `NamedDependency[...]` for Litestar DI.

<workflow>

## Workflow

1. Confirm domain packages are importable dotted roots following consistent module conventions.
2. Apply `include_features`, `exclude_features`, or `feature_filter` when deploying feature subsets so excluded packages are never imported.
3. Register `AutowirePlugin(AutowireConfig(...))` **before** `SecurityPlugin` in `Litestar(plugins=[...])`.
4. Let `detect_integrations=True` wire `"dishka"` / `"queues"` automatically or pass explicit `integrations` (set `detect_integrations=False` to opt out); configure Dishka containers and queue plugins in their own modules.
5. Isolate dynamic-package tests with `clear_autowire_cache()`. See [Testing](references/testing.md).

</workflow>

<guardrails>

## Guardrails

- **Do not describe Autowire as recursive domain discovery.** It inspects the configured root and direct feature children; target component packages may themselves contain nested regular or PEP 420 subpackages (walked in sorted post-order).
- **Do not claim arbitrary function handler discovery.** Autowire registers `Controller` subclasses defined directly in inspected modules and decorated `EventListener` instances (`fn is not None`).
- **Do not invent unlisted symbols or wrapper types.** Stick strictly to the public `litestar_autowire` exports (`AutowirePlugin`, `AutowireConfig`, `AutowireContext`, `AutowireIntegration`, `AutowireLoader`, `DishkaIntegration`, `FeatureFilter`, `QueuesIntegration`, `clear_autowire_cache`, `discover_*`, `find_*`), plus `detect_integrations` from `litestar_autowire.integrations`; use `AutowireLoader` for custom task/handler registries (such as SAQ).
- **Do not suppress dependency `ImportError`s.** Absent target modules/packages are skipped; missing nested imports inside existing modules or nested subpackages must propagate.
- **Do not expect `"dishka"` to overwrite an explicit `router_class`.** `DishkaIntegration` preserves a user-supplied `router_class` and only selects `DishkaRouter` when `router_class=None`.
- **Do not reuse a Dishka-registered `Controller` class across unit tests without restoring `get_route_handlers` or calling `setup_dishka`.** `DishkaRouter.register` mutates `ControllerSubclass.get_route_handlers` in-place.
- **Do not name custom integrations `"dishka"` or `"queues"`.** Built-in name collisions fail validation.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] `domain_packages` contains importable dotted roots matching the source layout, with `Controller` classes defined (not re-exported) in component modules.
- [ ] Feature filters (`include_features`, `exclude_features`, `feature_filter`) skip excluded siblings before import and reuse `config.load_queue_tasks()` in workers.
- [ ] `AutowirePlugin` is registered **before** `SecurityPlugin` (or any plugin inspecting `app_config.route_handlers` during `on_app_init`).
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

- [Discovery](references/discovery.md) — package traversal, pre-import feature filtering, PEP 420 behavior, worker helpers, caches, import failures
- [Integrations](references/integrations.md) — auto-detection (`detect_integrations`), custom integrations, `AutowireLoader`, `resolve_dotted_callable`, router wrapping, Dishka + `NamedDependency`, Queues
- [Testing](references/testing.md) — cache isolation, feature-filter tests, `get_route_handlers` restoration, package-discovery tests
- [Litestar Routing](../litestar/references/handlers.md) — controller and manual router composition
- [Litestar Plugins](../litestar/references/plugins.md) — plugin ordering and lifecycle
- [Litestar DI](../litestar/references/di-and-dishka.md) — `Provide()` and Dishka selection

## Official References

- <https://github.com/cofin/litestar-autowire/releases/tag/v0.3.0>
- <https://github.com/cofin/litestar-autowire/tree/v0.3.0/litestar_autowire>
- <https://github.com/cofin/litestar-autowire/blob/v0.3.0/tests/unit/test_autowire_plugin.py>

## Shared Styleguide Baseline

- [General](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
- [Testing](../litestar-styleguide/references/testing.md)
