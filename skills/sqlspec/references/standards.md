# SQLSpec Standards & Mypyc Patterns

- **Runtime requirements**: Python `>=3.11`, `librt>=0.17.0`, `sqlglot>=30.38.0`, `msgspec>=0.23` (`encode_lines`/`decode_lines` for JSONL).
- **No `from __future__ import annotations`** in core, driver, or adapter config modules (runtime introspection). Use stringified hints for non-builtins and built-in generics in those modules (`config: "SQLConfig"`, `-> "list[str]"`), keeping `TYPE_CHECKING` blocks for type-only imports.
- **PEP 562 lazy barrels**: public barrel packages (`sqlspec`, `sqlspec.dialects`, `sqlspec.extensions.events`, `sqlspec.extensions.adk`, `sqlspec.storage`, `sqlspec.storage.backends`) use `__getattr__`, `__dir__`, and `_EXPORTS` (and `sqlspec.utils` has an empty `__all__`) to defer optional/heavy imports.
- **Type guards**: prefer `sqlspec.utils.type_guards` (`supports_where`, `is_readable`, `has_array_interface`, `has_cursor_metadata`, `has_expression_and_sql`, `has_expression_and_parameters`, `is_statement_filter`) over ad-hoc `hasattr()`.
- **Testing**: use function-based pytest tests, `pytest-databases` service fixtures (`postgres_service`, etc.), and `tempfile.NamedTemporaryFile` (not `:memory:`) for pooling tests.
- **Mypyc data classes**: use `__slots__` with explicit `__init__`, `__repr__`, `__eq__`, `__hash__` instead of `@dataclass` in compiled core/driver modules. Avoid `@runtime_checkable` on `Protocol` classes unless runtime `isinstance()` checks are required.
- **Dataclass factory constants**: define module-level `Final` defaults instead of referencing `cls.field_name` inside `@classmethod` factories (mypyc rejects class-object instance-attribute access):

```python
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from collections.abc import Mapping

_DEFAULT_MAX_RETRIES: Final[int] = 10


@dataclass(frozen=True)
class RetryConfig:
    max_retries: int = _DEFAULT_MAX_RETRIES

    @classmethod
    def from_features(cls, driver_features: "Mapping[str, Any]") -> "RetryConfig":
        return cls(max_retries=int(driver_features.get("max_retries", _DEFAULT_MAX_RETRIES)))
```

- **No runtime `anyio`**: use `sqlspec.utils.concurrency` and `asyncio.Runner(loop_factory=create_event_loop)` in async code and tests.
