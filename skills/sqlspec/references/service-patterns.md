# Service Patterns

- [`SQLSpecAsyncService` & `SQLSpecSyncService`](#sqlspecasyncservice--sqlspecsyncservice)
- [Config-Backed Service Pattern](#config-backed-service-pattern)
- [Named SQL Templates & Direct Driver Calls](#named-sql-templates--direct-driver-calls)
- [Variadic `*filters` & Litestar `create_filter_dependencies`](#variadic-filters--litestar-create_filter_dependencies)

For lightweight patterns and fixtures, see [patterns.md](patterns.md). For Dishka provider wiring, see [dishka-integration.md](dishka-integration.md).

## `SQLSpecAsyncService` & `SQLSpecSyncService`

Compiled bases in `sqlspec.service` (`@mypyc_attr(allow_interpreted_subclasses=True)`, slotted subclasses supported) operate in two mutually exclusive modes:

- **Session-backed**: `SQLSpecAsyncService(driver)` — holds a request-scoped driver.
- **Config-backed**: `SQLSpecAsyncService(config=db_config, loader=loader)` — checks out short-lived connections per call via `self.provide_session()`.

| Method | Purpose |
| --- | --- |
| `provide_session(session=None)` | Yields explicit `session`, active transaction session, bound `self.driver`, or fresh `config.provide_session()` |
| `paginate(stmt, /, *filters, schema_type=None, session=None, **kw)` | Dispatches to `paginate_cursor` on `CursorFilter`, else `paginate_limit_offset` |
| `paginate_limit_offset(...)` / `paginate_cursor(...)` | Returns `OffsetPagination[T]` / `CursorPagination[T]` (`limit + 1` lookahead) |
| `get_one(stmt, /, *parameters, schema_type=..., error_message=..., session=None)` | Single row or `NotFoundError` |
| `exists(stmt, /, *parameters, session=None, **kw)` | Boolean existence check |
| `begin_transaction(session=None)` | Commits on clean exit, rolls back on error; nested calls use savepoints |
| `begin()` / `commit()` / `rollback()` | Low-level transaction control |

## Config-Backed Service Pattern

```python
from sqlspec import StatementStack
from sqlspec.adapters.asyncpg import AsyncpgConfig, AsyncpgDriver
from sqlspec.loader import SQLFileLoader
from sqlspec.service import SQLSpecAsyncService


class OrderService(SQLSpecAsyncService[AsyncpgDriver]):
    def __init__(self, config: AsyncpgConfig, loader: SQLFileLoader) -> None:
        super().__init__(config=config, loader=loader)

    async def get_order(self, order_id: str) -> Order:
        return await self.get_one(
            self.loader.get_sql("get-order"),
            order_id=order_id,
            schema_type=Order,
            error_message=f"Order {order_id} not found",
        )

    async def import_order_bundle(self, order_id: str, raw_bytes: bytes, items: list[tuple[str, int]]) -> None:
        checksum = await upload_and_hash(order_id, raw_bytes)
        stack = (
            StatementStack()
            .push_execute(self.loader.get_sql("upsert-order-checksum"), order_id=order_id, checksum=checksum)
            .push_execute_many(self.loader.get_sql("insert-order-item"), items)
        )
        async with self.provide_session() as session, session.transaction():
            await session.execute_stack(stack)
```

Keep slow I/O (Argon2 hashing, HTTP calls, object uploads, LLM streaming) outside `provide_session()`. Batch multi-statement writes with `StatementStack`, and prefer injected `SQLFileLoader` over module globals.

## Named SQL Templates & Direct Driver Calls

| Need | Call |
| --- | --- |
| Scalar / count / existence | `driver.select_value(...)` |
| One row, must exist | `driver.select_one(...)` / `self.get_one(...)` |
| One row, optional | `driver.select_one_or_none(...)` |
| List of rows | `driver.select(...)` or `self.paginate(...)` |
| Mutation without return | `driver.execute(...)` |

Pass `**slots` to `loader.get_sql(name, **slots)` for `/* slot: <name> */` templates (see [loader.md](loader.md)).

## Variadic `*filters` & Litestar `create_filter_dependencies`

Pass `*filters` positionally between the SQL statement and keyword arguments:

```python
from litestar import get
from litestar.di import NamedDependency, Provide
from litestar.params import SkipValidation
from sqlspec.adapters.asyncpg import AsyncpgDriver
from sqlspec.core import OffsetPagination
from sqlspec.core.filters import FilterTypes
from sqlspec.extensions.litestar.providers import create_filter_dependencies
from uuid import UUID

order_deps = create_filter_dependencies(
    {
        "id_filter": UUID,
        "search": "name,reference",
        "pagination_type": "limit_offset",
        "pagination_size": 20,
        "created_at": True,
        "updated_at": True,
        "sort_field": "created_at",
        "sort_order": "desc",
    }
)


def provide_order_service(db_session: NamedDependency[AsyncpgDriver]) -> OrderService:
    return OrderService(db_session)


@get("/orders", dependencies={**order_deps, "orders_service": Provide(provide_order_service)})
async def list_orders(
    orders_service: NamedDependency[OrderService],
    filters: NamedDependency[SkipValidation[list[FilterTypes]]],
) -> OffsetPagination[Order]:
    return await orders_service.paginate(orders_service.loader.get_sql("list-orders"), *filters, schema_type=Order)
```

For Dishka-backed Litestar apps, set `extension_config={"litestar": {"disable_di": True, "manage_lifespan": True}}` and inject via `FromDishka` (see [dishka-integration.md](dishka-integration.md)). For SQLAlchemy ORM services and `advanced_alchemy.extensions.litestar`, use the `advanced-alchemy` skill.
