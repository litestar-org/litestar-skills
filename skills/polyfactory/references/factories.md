# Factories

- [Per-Backend Factory Bases](#per-backend-factory-bases)
- [Build Helpers](#build-helpers)
- [Field Customization](#field-customization)
- [Default Factory Registration](#default-factory-registration)
- [Determinism, Optionals, and Collection Bounds](#determinism-optionals-and-collection-bounds)
- [Backend-Specific Options](#backend-specific-options)
- [Dynamic Creation and coverage()](#dynamic-creation-and-coverage)
- [Persistence Protocols and SQLAlchemy](#persistence-protocols-and-sqlalchemy)

Reference for selecting and configuring polyfactory bases. The factory base owns model introspection; a mismatched base raises `ConfigurationException`.

## Per-Backend Factory Bases

| Model kind | Factory base | Module |
| --- | --- | --- |
| `pydantic.BaseModel` | `ModelFactory[T]` | `polyfactory.factories.pydantic_factory` |
| `@dataclass` | `DataclassFactory[T]` | `polyfactory.factories.dataclass_factory` |
| `msgspec.Struct` | `MsgspecFactory[T]` | `polyfactory.factories.msgspec_factory` |
| `@attrs.define` / `attr.s` | `AttrsFactory[T]` | `polyfactory.factories.attrs_factory` |
| `TypedDict` | `TypedDictFactory[T]` | `polyfactory.factories.typed_dict_factory` |
| Beanie `Document` | `BeanieDocumentFactory[T]` | `polyfactory.factories.beanie_odm_factory` |
| Odmantic `Model` / `EmbeddedModel` | `OdmanticModelFactory[T]` | `polyfactory.factories.odmantic_odm_factory` |
| SQLAlchemy declarative | `SQLAlchemyFactory[T]` | `polyfactory.factories.sqlalchemy_factory` |

`polyfactory.factories.__all__` exports only `BaseFactory`, `DataclassFactory`, and `TypedDictFactory`. Polyfactory supports Python 3.9 through 3.15.

Polyfactory infers `__model__` from a single concrete generic argument (`class WidgetFactory(DataclassFactory[Widget]): pass`). Set `__model__` explicitly when unparameterized or ambiguous.

## Build Helpers

| Method | Returns | Notes |
| --- | --- | --- |
| `build(**overrides)` | `T` | One in-memory instance |
| `batch(n, **overrides)` | `list[T]` | List of `n` instances |
| `coverage(**overrides)` | iterator of `T` | Minimal representative variant coverage |
| `create_sync(**overrides)` / `create_batch_sync(n)` | persisted `T` / `list[T]` | Requires `__sync_persistence__` or `__session__` |
| `create_async(**overrides)` / `create_batch_async(n)` | persisted `T` / `list[T]` | Requires `__async_persistence__` or `__async_session__` |
| `seed_random(seed)` | `None` | Reseeds `cls.__random__` and `cls.__faker__` |
| `BaseFactory.add_provider(type_, fn)` | `None` | Registers a process-wide generator for `type_` |

There is no `build_async()`; async helpers build synchronously, then await persistence.

## Field Customization

```python
from polyfactory import Ignore, PostGenerated, Require, Use
from polyfactory.decorators import post_generated
from polyfactory.factories.dataclass_factory import DataclassFactory


def _slug_from_title(name: str, values: dict[str, object]) -> str:
    return str(values["title"]).lower().replace(" ", "-")


class ArticleFactory(DataclassFactory[Article]):
    status = "draft"
    total_cents = Use(DataclassFactory.__random__.randint, 100, 10_000)
    internal_note = Ignore()
    tenant_id = Require()
    slug = PostGenerated(_slug_from_title)

    @post_generated
    @classmethod
    def summary(cls, title: str) -> str:
        return f"Summary: {title}"
```

- Literal class attributes pin the value across builds; `Use(fn, *args, **kwargs)` re-evaluates per build.
- `Ignore()` defers to model defaults; `Require()` demands a kwarg or raises `MissingBuildKwargException`. Always instantiate both (`Ignore()`, `Require()`).
- `PostGenerated(fn, *args, **kwargs)` receives `(field_name, generated_values, *args, **kwargs)`. `@post_generated` must sit **above** `@classmethod` and receives matching field names directly.

## Default Factory Registration

Set `__set_as_default_factory_for_type__ = True` so nested fields of that model use the custom factory automatically. Polyfactory pre-registers `ModelFactory`, `DataclassFactory`, `TypedDictFactory`, `MsgspecFactory`, `BeanieDocumentFactory`, and `OdmanticModelFactory`. Import `polyfactory.factories.attrs_factory` or `polyfactory.factories.sqlalchemy_factory` before resolving nested attrs or SQLAlchemy models automatically.

## Determinism, Optionals, and Collection Bounds

- `__random_seed__ = 42` calls `cls.seed_random(42)` during class creation; call `Factory.seed_random(42)` to reset in tests.
- Custom Faker: set `__faker__ = Faker(locale="en_US")` and call `__faker__.seed_instance(42)`. Never pass `Faker(seed=...)`.
- `__allow_none_optionals__` defaults to `True`; `__use_defaults__` defaults to `False` (unused on `TypedDictFactory`); `__use_examples__` defaults to `False` (samples `examples` metadata on `Field` / `Meta` for `build()` and `coverage()`).
- `__randomize_collection_length__` defaults to `False` (always emits length `1` and ignores bounds). When `True`, respects `__min_collection_length__` (default `0`) and `__max_collection_length__` (default `5`); `min > max` raises `ConfigurationException`.
- `__check_model__` defaults to `True`, rejecting `Use` / `PostGenerated` / `Ignore` / `Require` names absent from the model.
- Prefer overriding `get_provider_map()` on a subclass over mutating global `BaseFactory.add_provider`.
- Forward-reference and nested-base hooks: `BaseFactory.__forward_references__`, `BaseFactory.__base_factory_overrides__`, and `ModelFactory.__forward_ref_resolution_type_mapping__`.

## Backend-Specific Options

- **`ModelFactory` (Pydantic)**: `__by_name__: ClassVar[bool] = False` validates via `model_validate(kwargs, by_name=True)` (requires `pydantic >= 2.11`) and respects `Field(alias=...)` as well as `validation_alias=...` (`polyfactory >= 3.5.1`). Pass `factory_use_construct=True` to `build()` / `coverage()` to bypass validation via `model_construct`.
- **`TypedDictFactory`**: supports `Required`, `NotRequired`, and `ReadOnly` (including `typing_extensions.ReadOnly` and `total=False`).
- **`MsgspecFactory`**: supports `msgspec.Struct`, `msgspec.UnsetType` (`UNSET`), `msgspec.msgpack.Ext`, `msgspec.Meta` constraints, and `Meta(examples=[...])` when `__use_examples__ = True`.

## Dynamic Creation and `coverage()`

```python
import pytest
from polyfactory.factories.dataclass_factory import DataclassFactory

WidgetFactory = DataclassFactory.create_factory(Widget)


@pytest.mark.parametrize("contact", list(ContactFactory.coverage()))
def test_contact_dispatch(contact: Contact) -> None: ...
```

`coverage()` emits the fewest instances covering supported variants (longest field dictates count; shorter fields reuse variants; no Cartesian product). Optional fields cover both the wrapped type and `None`; collection length bounds are ignored; recursive models are unsupported. Use Hypothesis for exhaustive input-space exploration.

## Persistence Protocols and SQLAlchemy

Implement `SyncPersistenceProtocol[T]` (`save`, `save_many`) for `__sync_persistence__`, or `AsyncPersistenceProtocol[T]` (`async def save`, `async def save_many`) for `__async_persistence__`.

`SQLAlchemyFactory` defaults all four graph flags to `True`: `__set_primary_key__`, `__set_foreign_keys__`, `__set_relationships__`, and `__set_association_proxy__` (skips read-only proxies without a `creator`). Override them when tests need smaller graphs or DB-generated keys:

```python
from polyfactory.factories.sqlalchemy_factory import (
    SQLAlchemyFactory,
    SQLAlchemyPersistenceMethod,
)


class OrderModelFactory(SQLAlchemyFactory[OrderModel]):
    __set_primary_key__ = False
    __set_relationships__ = False
    __set_association_proxy__ = False
    __async_session__ = async_session
    __persistence_method__ = SQLAlchemyPersistenceMethod.FLUSH
```

- Respects `init=False` on `MappedAsDataclass` and custom `collection_class` relationships.
- Generates `Computed(...)` columns on `build()`, skipping them on `create_sync()` / `create_async()`.
- Accepts `__session__` or `__async_session__` (instance, callable, or scoped session). Default `__persistence_method__` is `COMMIT`; use `FLUSH` for rollback-isolated tests. Async persistence refreshes saved instances and leaves the supplied session open.
