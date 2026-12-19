# Discovery

Autowire 0.3.0 discovers components from dotted domain package roots. Pass a
string or iterable of strings to `domain_packages`; the normalized public value
is a tuple.

## Package traversal

For each configured root, discovery returns feature packages in sorted order:

1. The configured root package itself (subject to feature-filter selection below).
2. Each direct importable child package reported by `pkgutil.iter_modules()` (regular packages, including `_`-prefixed or hyphenated ones).
3. Each direct visible child directory found under every entry in the root
   package's `__path__`.

The filesystem scan is what supports PEP 420 namespace domains without
`__init__.py`. Child directories beginning with `_` or `.` are ignored during
the filesystem scan. Domain discovery does not recursively treat grandchildren
as new feature packages.

The configured root must expose `__path__`. A missing configured root or a
module without `__path__` contributes no components and emits a warning.

## Pre-import feature filtering

Filter feature packages **before** any child module is imported using
`include_features`, `exclude_features`, and `feature_filter` (`FeatureFilter = Callable[[str], bool]`):

```python
from litestar_autowire import AutowireConfig

config = AutowireConfig(
    domain_packages=["my_app.domains"],
    include_features=["accounts", "billing"],
    exclude_features=["legacy"],
    feature_filter=lambda name: not name.startswith("experimental_"),
)
```

Selection rules:

- **Precedence**: `exclude_features` overrides both `include_features` and `feature_filter`.
- **Root inclusion**: the domain root package itself is included when unfiltered or when only `exclude_features` is set (and the root is not excluded); it is omitted when `include_features` or `feature_filter` is set unless the root package name is explicitly listed in `include_features`.
- **Unmatched warning**: `AutowirePlugin` logs a warning if an `include_features` entry matches no discovered feature package when the domain root resolves to at least one package.
- **Predicate memoization**: `AutowirePlugin` memoizes `feature_filter` once per `on_app_init` and passes the resolved package list downstream so integrations do not re-evaluate the predicate.
- **Non-callable validation**: passing a non-callable, non-`None` `feature_filter` raises `TypeError`.

Excluded siblings are skipped before import across controllers, listeners, `"queues"`, and `AutowireLoader`.

## Controller discovery

The default controller module names are:

```python
("controllers", "routes", "controller", "route")
```

For every selected feature package and configured module name, Autowire:

1. Imports `<feature_package>.<module_name>` when it exists.
2. If that target is a package, walks nested regular and PEP 420 namespace
   subpackages in sorted post-order (including subpackage `__init__.py` and
   `_`-prefixed modules inside `controllers/`).
3. Selects public `Controller` subclasses defined directly in each inspected
   module.
4. Deduplicates selected classes by object identity.

Imported or re-exported controller classes are excluded because their
`__module__` does not match the inspected module. The `Controller` base class
and names beginning with `_` are also excluded.

## Listener discovery

The default listener module names are:

```python
("events", "listeners")
```

Listener discovery follows the same module traversal as controllers and selects
objects that are instances of Litestar's `EventListener` with a bound callable
(`getattr(value, "fn", None) is not None`, skipping undecorated instances).
Results include imported and `_`-prefixed listeners bound in inspected modules,
are deduplicated by object identity, and are appended to `AppConfig.listeners`.

Disable either built-in component type explicitly:

```python
from litestar_autowire import AutowireConfig

config = AutowireConfig(
    domain_packages=["my_app.domains"],
    discover_controllers=False,
    discover_listeners=True,
)
```

Autowire does not discover standalone route-handler functions. Put routes on a
`Controller`, write a custom integration, or compose those handlers manually.

## Optional task discovery & worker helpers

Core discovery does not inspect task decorators. The built-in `queues`
integration discovers task modules matching `task_modules` (default `("jobs",)`):

- Unfiltered roots call `litestar_queues.discover_tasks(package_name, subpackage=module_name, force_reload=force_reload)`.
- Filtered roots (`include_features`, `exclude_features`, or `feature_filter`) walk only allowed feature packages using `litestar_queues.load_task_modules` and `litestar_queues.get_task_registry` so excluded siblings are never imported.

Worker and CLI processes that do not construct the full Litestar app can reuse
the same `AutowireConfig` directly:

```python
features = config.resolve_feature_packages()
task_names = config.load_queue_tasks()
```

See [Integrations](integrations.md) for the Queues boundary and
`force_reload_tasks`.

## Import failure behavior

Autowire distinguishes an optional target that is absent from a broken target
that imports a missing dependency:

- Missing configured package: warn and skip it.
- Missing controller, listener, or loader target module: skip it.
- `ModuleNotFoundError` raised by a dependency inside an existing package,
  target module, or nested controller/listener subpackage: re-raise it unchanged.
- Other import exceptions: re-raise them unchanged.

Never catch these errors broadly around app construction. A broken domain must
fail startup instead of disappearing from the route or listener registry.

## Discovery caches

The process-local caches cover:

- feature packages per configured root;
- controller results per package/module-name tuple (bypassed when `feature_filter` is set);
- listener results per package/module-name tuple (bypassed when `feature_filter` is set);
- successful optional module imports;
- missing optional module results.

Public discovery functions accept bare strings (normalized to single-element
tuples without splitting characters), deduplicate iterables, accept keyword-only
`include_features`, `exclude_features`, and `feature_filter` arguments, and
return copies where appropriate so callers cannot mutate cached lists:

- `discover_feature_packages(packages, *, include_features=None, exclude_features=(), feature_filter=None)` -> `tuple[str, ...]`
- `discover_controllers(packages, module_names=("controllers", "routes", "controller", "route"), *, include_features=None, exclude_features=(), feature_filter=None)` -> `list[type[Controller]]`
- `discover_listeners(packages, module_names=("events", "listeners"), *, include_features=None, exclude_features=(), feature_filter=None)` -> `list[EventListener]`
- `discover_queue_tasks(packages, module_names=("jobs",), *, force_reload=False, include_features=None, exclude_features=(), feature_filter=None)` -> `tuple[str, ...]`
- `find_controllers_in_module(module)` -> `list[type[Controller]]`
- `find_listeners_in_module(module)` -> `list[EventListener]`

Clear every cache with:

```python
from litestar_autowire import clear_autowire_cache

clear_autowire_cache()
```

Clear caches when tests alter `sys.path` or `sys.modules`, when dynamic package
contents change, and before intentional rediscovery in reload tooling.

## Related references

- [Integrations](integrations.md)
- [Testing](testing.md)
- [Skill overview](../SKILL.md)

## Tagged source

- <https://github.com/cofin/litestar-autowire/blob/v0.3.0/litestar_autowire/discovery.py>
- <https://github.com/cofin/litestar-autowire/blob/v0.3.0/litestar_autowire/plugin.py>
