# Pytest Integration

- [register_fixture Decorator](#register_fixture-decorator)
- [Naming, Scope, and Separate Registration](#naming-scope-and-separate-registration)
- [Cross-Model Wiring](#cross-model-wiring)
- [Async Persistence and Collection Boundary](#async-persistence-and-collection-boundary)
- [Interaction with parametrize](#interaction-with-parametrize)

Invoke `register_fixture` in a pytest-collected test module or `conftest.py`; installing polyfactory alone does not register factory classes automatically.

## `@register_fixture` Decorator

```python
from polyfactory.factories.dataclass_factory import DataclassFactory
from polyfactory.pytest_plugin import register_fixture


@register_fixture
class OrderFactory(DataclassFactory[Order]):
    pass


def test_order(order_factory: type[OrderFactory]) -> None:
    order = order_factory.build()
    assert order.id > 0
```

- Returns `OrderFactory` unchanged, so direct `OrderFactory.build()` imports continue to work.
- Injects a snake-cased fixture (`order_factory`) returning the factory **class** (not a model instance).

## Naming, Scope, and Separate Registration

Defaults: `scope="function"`, `autouse=False`, snake-cased class name (`HTTPSessionFactory` → `http_session_factory`). Override any parameter:

```python
@register_fixture(scope="session", autouse=False, name="orders")
class OrderFactory(DataclassFactory[Order]):
    pass
```

When the factory class lives in `tests/factories.py`, register it from `tests/conftest.py`:

```python
from polyfactory.pytest_plugin import register_fixture
from tests.factories import OrderFactory

register_fixture(OrderFactory, name="orders")
```

Passing a non-`BaseFactory` subclass raises `ParameterException`.

## Cross-Model Wiring

Use `__set_as_default_factory_for_type__ = True` for broad nested reuse, or `Use(CustomerFactory.build)` for a local override on one parent factory:

```python
from polyfactory import Use
from polyfactory.factories.dataclass_factory import DataclassFactory
from polyfactory.pytest_plugin import register_fixture


@register_fixture
class CustomerFactory(DataclassFactory[Customer]):
    __set_as_default_factory_for_type__ = True


@register_fixture
class OrderFactory(DataclassFactory[Order]):
    customer = Use(CustomerFactory.build)
```

## Async Persistence and Collection Boundary

`create_async()` / `create_batch_async()` require an async persistence handler (built into `BeanieDocumentFactory` or configured via `__async_persistence__` / `__async_session__`). There is no `build_async()`.

`register_fixture` mutates the caller's module globals, so calling it inside a non-collected helper module registers nothing with pytest. Skip registering factories used in only one test — call `.build()` inline instead.

## Interaction with `parametrize`

Call fixtures inside the test body; call classmethod `coverage()` at module collection time:

```python
@pytest.mark.parametrize("status", ["pending", "paid", "shipped"])
def test_order_status(order_factory: type[OrderFactory], status: str) -> None:
    order = order_factory.build(status=status)
    assert order.status == status


@pytest.mark.parametrize("contact", list(ContactFactory.coverage()))
def test_contact_dispatch(contact: Contact) -> None: ...
```
