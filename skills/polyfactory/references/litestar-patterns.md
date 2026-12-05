# Litestar patterns

How polyfactory fits into a Litestar test suite. The companion `litestar-testing` skill covers `TestClient`/`AsyncTestClient` setup; this page covers what to feed them.

## The default pairing

```python
# tests/factories.py
from polyfactory.factories.msgspec_factory import MsgspecFactory

from myapp.dtos import CreateOrderDTO


class CreateOrderDTOFactory(MsgspecFactory[CreateOrderDTO]):
    pass
```

```python
# tests/conftest.py
from polyfactory.pytest_plugin import register_fixture

from tests.factories import CreateOrderDTOFactory


register_fixture(CreateOrderDTOFactory)
```

```python
# tests/test_orders.py
from __future__ import annotations

import msgspec
import pytest
from litestar.testing import AsyncTestClient

from tests.factories import CreateOrderDTOFactory


@pytest.mark.anyio
async def test_create_order(
    client: AsyncTestClient,
    create_order_dto_factory: type[CreateOrderDTOFactory],
) -> None:
    payload = create_order_dto_factory.build()
    response = await client.post("/orders", json=msgspec.to_builtins(payload))

    assert response.status_code == 201
```

The factory provides validation-passing data; the test focuses on the request/response contract. `client` comes from your `litestar-testing` fixtures — see that skill for `AsyncTestClient` lifespan + DI override patterns.

## Backend → factory base, in Litestar projects

| Litestar use site | Model backend | Factory base |
| --- | --- | --- |
| Handler input DTO via `data: JSONBody[MyDTO]` | usually `msgspec.Struct` (fastest path) | `MsgspecFactory` |
| Pydantic input DTO | `pydantic.BaseModel` | `ModelFactory` |
| Response model with attrs (legacy) | `@attrs.define` | `AttrsFactory` |
| Domain model → SQLAlchemy via `advanced-alchemy` | declarative `Base` | `SQLAlchemyFactory` |
| msgspec event payload (Channels, SAQ, etc.) | `msgspec.Struct` | `MsgspecFactory` |

If you mix backends (Pydantic for HTTP boundaries, msgspec for internal events), keep one factory per model and don't try to share base classes — the introspection rules differ.

## Parametrizing handler tests via `coverage()`

For handlers that accept DTOs containing union or tagged-union fields, `coverage()` produces a minimal set of DTO instances that covers the supported field variants. Drive `parametrize` with it to exercise each dispatch path:

```python
import msgspec
import pytest
from litestar.testing import AsyncTestClient
from polyfactory.factories.msgspec_factory import MsgspecFactory


class RetailOrderLine(msgspec.Struct, tag="retail"):
    sku: str


class WholesaleOrderLine(msgspec.Struct, tag="wholesale"):
    bulk_sku: str


class CreateOrderDTO(msgspec.Struct):
    line: RetailOrderLine | WholesaleOrderLine


class CreateOrderDTOFactory(MsgspecFactory[CreateOrderDTO]):
    pass


@pytest.mark.anyio
@pytest.mark.parametrize("payload", list(CreateOrderDTOFactory.coverage()))
async def test_create_order_all_variants(
    client: AsyncTestClient,
    payload: CreateOrderDTO,
) -> None:
    response = await client.post("/orders", json=msgspec.to_builtins(payload))
    assert response.status_code in (201, 202)
```

One test function, one parametrize, every dispatch branch covered. Beats hand-rolling discriminator-aware fixtures.

## Generating advanced-alchemy model data

```python
from polyfactory.factories.sqlalchemy_factory import SQLAlchemyFactory
from polyfactory.pytest_plugin import register_fixture

from myapp.db.models import Order  # advanced_alchemy.base.UUIDBase or similar


@register_fixture
class OrderModelFactory(SQLAlchemyFactory[Order]):
    __set_as_default_factory_for_type__ = True
    __set_primary_key__ = False
    __set_relationships__ = False
    __set_association_proxy__ = False
```

Polyfactory 3 defaults primary keys, foreign keys, relationships, and association proxies to enabled. Set the graph flags explicitly for repository tests:

- `__set_primary_key__ = False` lets the database assign the key.
- `__set_relationships__ = False` avoids recursively populating ORM relationships.
- `__set_association_proxy__ = False` avoids materializing association proxies and their relationship graphs.

Build at the repository boundary when the repository owns persistence:

```python
@pytest.mark.anyio
async def test_order_repo(order_repository, order_model_factory) -> None:
    order = order_model_factory.build()
    persisted = await order_repository.add(order)
    assert persisted.id is not None
```

When the factory owns persistence instead, configure `__session__` / `__async_session__` and call `create_sync()` / `create_async()`. Polyfactory defaults to commit; select `SQLAlchemyPersistenceMethod.FLUSH` when the test owns the transaction and needs rollback isolation.

## SAQ task payload generation

```python
import msgspec

from polyfactory.factories.msgspec_factory import MsgspecFactory
from polyfactory.pytest_plugin import register_fixture

from myapp.tasks import EmailJobPayload


@register_fixture
class EmailJobPayloadFactory(MsgspecFactory[EmailJobPayload]):
    pass


@pytest.mark.anyio
async def test_email_task(email_job_payload_factory, queue) -> None:
    payload = email_job_payload_factory.build()
    job = await queue.enqueue("send_email", **msgspec.to_builtins(payload))
    assert job.status == "queued"
```

For SAQ task tests, factories provide the task payload; the queue fixture (function- or session-scoped, depending on isolation needs) dispatches.

## Channels event-system tests

When testing realtime event publishing with `ChannelsPlugin`, build event payloads with a `MsgspecFactory` and publish directly through the plugin:

```python
import msgspec
import pytest
from litestar.channels import ChannelsPlugin


@pytest.mark.anyio
async def test_order_event_publishes(
    channels_plugin: ChannelsPlugin,
    order_created_event_factory: type[OrderCreatedEventFactory],
) -> None:
    event = order_created_event_factory.build()
    async with channels_plugin.start_subscription(["orders"]) as subscriber:
        channels_plugin.publish(msgspec.json.encode(event), channels=["orders"])
        raw = await anext(subscriber.iter_events())
        assert msgspec.json.decode(raw, type=OrderCreatedEvent) == event
```

This pairs with the `litestar-testing` skill's WebSocket / Channels fixtures.

## When NOT to use polyfactory in Litestar tests

- **End-to-end smoke tests with hand-curated data.** When the test exists to demonstrate "this exact realistic payload works", inline the JSON. Factories add indirection that hides intent.
- **Property-based testing.** Polyfactory generates one realistic value per call. For exploring an input space (finding edge-case bugs), use [Hypothesis](https://hypothesis.readthedocs.io/) — it's a different tool for a different job.
- **Production seeding.** Don't reuse factories for `manage.py seed-demo-data`; they're test-only and will rot if used outside that context. Write a deterministic seeder script instead.

## Cross-skill links

- Request side: [`litestar-testing`](../../litestar-testing/SKILL.md) — TestClient/AsyncTestClient, lifespan, Guard mocks, DI overrides.
- Database fixtures: [`pytest-databases`](../../pytest-databases/SKILL.md) — container-based DB fixtures that pair with SQLAlchemy factories.
- Data shapes: [`msgspec`](../../msgspec/SKILL.md), [`advanced-alchemy`](../../advanced-alchemy/SKILL.md) for the model side; polyfactory inspects whatever those skills produce.
