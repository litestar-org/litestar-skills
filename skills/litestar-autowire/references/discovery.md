# Discovery

- [Package traversal](#package-traversal)
- [Pre-import feature filtering](#pre-import-feature-filtering)
- [Controller discovery](#controller-discovery)
- [Listener discovery](#listener-discovery)
- [Optional task discovery and worker helpers](#optional-task-discovery-and-worker-helpers)
- [Import failure behavior](#import-failure-behavior)
- [Discovery caches and public functions](#discovery-caches-and-public-functions)

Autowire discovers components from dotted domain package roots. Pass a string or iterable of strings to `domain_packages`; the normalized public value is a tuple.

## Package traversal

For each configured root, discovery returns feature packages in sorted order:

1. The configured root package itself (subject to feature-filter selection below).
2. Each direct importable child package reported by `pkgutil.iter_modules()`.
3. Each direct visible child directory under every entry in the root package's `__path__`.

The filesystem scan supports PEP 420 namespace domains without `__init__.py`. Child directories starting with `_` or `.` are skipped during the filesystem scan. Discovery does not recursively treat grandchildren as new feature packages.

A missing configured root or a module without `__path__` emits a warning and contributes no components.

## Pre-import feature filtering

Filter feature packages **before** any child module is imported using `include_features`, `exclude_features`, and `feature_filter` (`FeatureFilter = Callable[[str], bool]`):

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
- **Root inclusion**: the root package itself is included when unfiltered or when only `exclude_features` is set (and the root is not excluded). It is omitted when `include_features` or `feature_filter` is set unless the root package name is listed in `include_features`.
- **Unmatched warning**: `AutowirePlugin` warns if an `include_features` entry matches no discovered feature package when the root resolves at least one package.
- **Memoization**: `AutowirePlugin` evaluates `feature_filter` once per `on_app_init` and passes the resolved package list to integrations.
- **Validation**: a non-callable, non-`None` `feature_filter` raises `TypeError`.

Excluded siblings are skipped before import across controllers, listeners, `"queues"`, and `AutowireLoader`.

## Controller discovery

Default `controller_modules`: `("controllers", "routes", "controller", "route")`.

For each selected feature package and module name, Autowire:

1. Imports `<feature_package>.<module_name>` when present.
2. Walks nested regular and PEP 420 subpackages in sorted post-order (including subpackage `__init__.py` and `_`-prefixed modules inside `controllers/`).
3. Selects public `Controller` subclasses defined directly in each inspected module (`__module__` matches; base `Controller` and `_`-prefixed names are skipped).
4. Deduplicates selected classes by object identity.

Re-exported controller classes are ignored because their `__module__` differs from the inspected module.

## Listener discovery

Default `listener_modules`: `("events", "listeners")`.

Listener discovery uses the same traversal and selects `EventListener` instances with a bound callable (`getattr(value, "fn", None) is not None`, skipping undecorated instances). Results include imported and `_`-prefixed listeners bound in inspected modules, are deduplicated by identity, and append to `AppConfig.listeners`.

Disable either built-in type explicitly:

```python
from litestar_autowire import AutowireConfig

config = AutowireConfig(
    domain_packages=["my_app.domains"],
    discover_controllers=False,
    discover_listeners=True,
)
```

Standalone route-handler functions are not discovered; place routes on a `Controller`, write a custom integration, or wire them manually.

## Optional task discovery and worker helpers

Core discovery does not inspect task decorators. The built-in `"queues"` integration scans `task_modules` (default `("jobs",)`):

- Unfiltered roots call `litestar_queues.discover_tasks(package_name, subpackage=module_name, force_reload=force_reload)`.
- Filtered roots (`include_features`, `exclude_features`, or `feature_filter`) walk only allowed packages via `litestar_queues.load_task_modules` and `litestar_queues.get_task_registry` so excluded siblings are never imported.

Worker and CLI processes that do not construct the full Litestar app reuse the same config:

```python
features = config.resolve_feature_packages()
task_names = config.load_queue_tasks()
```

See [Integrations](integrations.md) for the Queues boundary and `force_reload_tasks`.

## Import failure behavior

- Missing configured package: warn and skip.
- Missing controller, listener, or loader target module: skip.
- `ModuleNotFoundError` from a dependency inside an existing package, module, or nested subpackage: re-raise unchanged.
- Any other import exception: re-raise unchanged.

Do not wrap app creation in broad `except ImportError` blocks; broken domains must fail startup loudly.

## Discovery caches and public functions

Process-local caches cover feature packages per root, controller/listener results per package and module tuple (bypassed when `feature_filter` is set), successful optional imports, and missing optional modules.

Public functions normalize bare strings without splitting characters, deduplicate iterables, accept keyword-only `include_features`, `exclude_features`, and `feature_filter`, and return copies where mutable:

- `discover_feature_packages(packages, *, include_features=None, exclude_features=(), feature_filter=None) -> tuple[str, ...]`
- `discover_controllers(packages, module_names=("controllers", "routes", "controller", "route"), *, include_features=None, exclude_features=(), feature_filter=None) -> list[type[Controller]]`
- `discover_listeners(packages, module_names=("events", "listeners"), *, include_features=None, exclude_features=(), feature_filter=None) -> list[EventListener]`
- `discover_queue_tasks(packages, module_names=("jobs",), *, force_reload=False, include_features=None, exclude_features=(), feature_filter=None) -> tuple[str, ...]`
- `find_controllers_in_module(module) -> list[type[Controller]]`
- `find_listeners_in_module(module) -> list[EventListener]`

Clear all caches with `clear_autowire_cache()` (imported from `litestar_autowire`) whenever tests change `sys.path`, `sys.modules`, or dynamic package contents.

## Related references

- [Integrations](integrations.md)
- [Testing](testing.md)
- [Skill overview](../SKILL.md)
