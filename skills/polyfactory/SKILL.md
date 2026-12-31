---
name: polyfactory
description: "Generate typed test fixtures with polyfactory ModelFactory, DataclassFactory, MsgspecFactory, SQLAlchemyFactory, and register_fixture. Use when authoring test factories or coverage() matrices. Don't use for production seeding."
license: MIT
user-invocable: false
disable-slash-command: true
---

# polyfactory

Typed test-data factories (`ModelFactory`, `DataclassFactory`, `MsgspecFactory`, `AttrsFactory`, `TypedDictFactory`, `SQLAlchemyFactory`, `BeanieDocumentFactory`, `OdmanticModelFactory`) for pytest and Litestar test suites.

## Rules

- Keep factories under `tests/` only; never import them from production code or reuse them for production seeding.
- Import backend-specific bases from concrete submodules (`polyfactory.factories.pydantic_factory`, `polyfactory.factories.msgspec_factory`, `polyfactory.factories.sqlalchemy_factory`, `polyfactory.factories.attrs_factory`), `register_fixture` from `polyfactory.pytest_plugin`, and `post_generated` from `polyfactory.decorators`. `polyfactory.factories.__all__` exports only `BaseFactory`, `DataclassFactory`, and `TypedDictFactory`.
- Match the factory base to the model backend and supply one concrete generic argument (`MsgspecFactory[MyDTO]`) or explicit `__model__`; mismatches or missing models raise `ConfigurationException`.
- Customize only asserted fields via literals or `Use(fn, *args, **kwargs)`; instantiate `Ignore()` and `Require()` (never assign the bare class); place `@post_generated` above `@classmethod` (inverted order raises `TypeError`).
- Pin determinism with `__random_seed__`, `Factory.seed_random(seed)`, or `__faker__.seed_instance(seed)`. Never pass `Faker(seed=...)` (`Faker.__init__` ignores it).
- Override `get_provider_map()` on a dedicated subclass for test-local generators instead of calling global `BaseFactory.add_provider(type_, fn)` unless cleaned up in a fixture.
- Use `@register_fixture` in `conftest.py` or a pytest-discovered test module for shared factories; call `.build()` inline for single-test usage.
- Treat `coverage()` as a minimal representative set (exhausted variants are reused, not Cartesian); use Hypothesis for property-based exploration.
- Use `create_async()` / `create_batch_async()` only with `__async_persistence__` or `__async_session__`; there is no `build_async()`.
- Use `PEP 604` unions (`T | None`), and set SQLAlchemy graph flags (`__set_primary_key__`, `__set_relationships__`, `__set_association_proxy__`) explicitly when repository tests need smaller graphs.
- Name sibling skills in prose: `litestar` (`TestClient` / `AsyncTestClient`), `msgspec`, `advanced-alchemy`, and `pytest-databases`.

## Minimal Litestar Handler Example

```python
import msgspec
import pytest
from litestar.testing import AsyncTestClient
from polyfactory.factories.msgspec_factory import MsgspecFactory
from polyfactory.pytest_plugin import register_fixture

from myapp.events import OrderCreatedEvent


@register_fixture
class OrderCreatedEventFactory(MsgspecFactory[OrderCreatedEvent]):
    pass


@pytest.mark.anyio
async def test_create_order_emits_event(
    client: AsyncTestClient,
    order_created_event_factory: type[OrderCreatedEventFactory],
) -> None:
    payload = order_created_event_factory.build()
    response = await client.post("/orders", json=msgspec.to_builtins(payload))
    assert response.status_code == 201
    assert response.json()["id"] == payload.id
```

## References

| File | Read when |
| --- | --- |
| [references/factories.md](references/factories.md) | Choosing a factory base, customizing fields, determinism, `ModelFactory.__by_name__`, `coverage()`, persistence protocols, or SQLAlchemy flags |
| [references/pytest-integration.md](references/pytest-integration.md) | Using `@register_fixture`, naming/scoping, collection boundaries, nested defaults, or `@pytest.mark.parametrize` |
| [references/litestar-patterns.md](references/litestar-patterns.md) | Pairing factories with Litestar `TestClient` / `AsyncTestClient`, `coverage()` route tests, `advanced-alchemy`, SAQ, or Channels |
