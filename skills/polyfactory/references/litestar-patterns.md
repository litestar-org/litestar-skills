# Litestar Patterns

- [Default Pairing](#default-pairing)
- [Backend to Factory Base](#backend-to-factory-base)
- [Parametrizing Handler Tests with coverage()](#parametrizing-handler-tests-with-coverage)
- [Generating Advanced Alchemy Models](#generating-advanced-alchemy-models)
- [SAQ Task Payloads and Channels Events](#saq-task-payloads-and-channels-events)
- [When Not to Use Polyfactory](#when-not-to-use-polyfactory)

Pairing polyfactory with Litestar test clients (see `litestar` for `TestClient` / `AsyncTestClient` setup, lifespan, and DI overrides).

## Default Pairing

```python
import msgspec
import pytest
from litestar.testing import AsyncTestClient
from polyfactory.factories.msgspec_factory import MsgspecFactory
from polyfactory.pytest_plugin import register_fixture

from myapp.dtos import CreateOrderDTO


@register_fixture
class CreateOrderDTOFactory(MsgspecFactory[CreateOrderDTO]):
    pass


@pytest.mark.anyio
async def test_create_order(
    client: AsyncTestClient,
    create_order_dto_factory: type[CreateOrderDTOFactory],
) -> None:
    payload = create_order_dto_factory.build()
    response = await client.post("/orders", json=msgspec.to_builtins(payload))
    assert response.status_code == 201
```

## Backend to Factory Base

| Litestar use site | Model backend | Factory base |
| --- | --- | --- |
| `data: JSONBody[MyDTO]` | `msgspec.Struct` | `MsgspecFactory` |
| Pydantic input DTO | `pydantic.BaseModel` | `ModelFactory` |
| Legacy attrs model | `@attrs.define` | `AttrsFactory` |
| `advanced-alchemy` ORM model | declarative `Base` | `SQLAlchemyFactory` |
| Channels / SAQ event payload | `msgspec.Struct` | `MsgspecFactory` |

Keep one factory per model; do not mix backends under one base class.

## Parametrizing Handler Tests with `coverage()`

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

## Generating Advanced Alchemy Models

```python
from polyfactory.factories.sqlalchemy_factory import SQLAlchemyFactory
from polyfactory.pytest_plugin import register_fixture

from myapp.db.models import Order


@register_fixture
class OrderModelFactory(SQLAlchemyFactory[Order]):
    __set_as_default_factory_for_type__ = True
    __set_primary_key__ = False
    __set_relationships__ = False
    __set_association_proxy__ = False
```

Build at the repository boundary when the repository owns persistence; use `__async_session__` + `SQLAlchemyPersistenceMethod.FLUSH` when the factory persists inside a rollback-isolated test transaction.

## SAQ Task Payloads and Channels Events

```python
import msgspec
import pytest
from litestar.channels import ChannelsPlugin
from polyfactory.factories.msgspec_factory import MsgspecFactory
from polyfactory.pytest_plugin import register_fixture


@register_fixture
class EmailJobPayloadFactory(MsgspecFactory[EmailJobPayload]):
    pass


@pytest.mark.anyio
async def test_email_task(email_job_payload_factory, queue) -> None:
    payload = email_job_payload_factory.build()
    job = await queue.enqueue("send_email", **msgspec.to_builtins(payload))
    assert job.status == "queued"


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

## When Not to Use Polyfactory

- **Hand-curated smoke tests**: inline explicit JSON when exact sample values are the point of the test.
- **Property-based testing**: use Hypothesis to explore edge-case input spaces.
- **Production seeding**: write a deterministic seeder script; keep factories test-only.

Sibling skills: `litestar`, `pytest-databases`, `msgspec`, and `advanced-alchemy`.
