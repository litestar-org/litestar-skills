# FastAPI Integration

- [Setup and Lifecycle](#setup-and-lifecycle)
- [Session and Service Injection](#session-and-service-injection)
- [Filters and Pagination](#filters-and-pagination)
- [Migrations and CLI](#migrations-and-cli)
- [End-to-End Example](#end-to-end-example)

Install `pip install 'advanced-alchemy[fastapi]'` (plus your DB driver; add `fastapi[standard]` for `fastapi_cli`). `advanced_alchemy.extensions.fastapi` subclasses the Starlette extension and adds `provide_service()` and `provide_filters()`.

## Setup and Lifecycle

Pass `app=app` (or call `alchemy.init_app(app)` later) to wrap lifespan startup/shutdown and install pure-ASGI session middleware. For custom lifespan composition, enter `async with alchemy.lifespan(app): yield`.

- `SQLAlchemyAsyncConfig` / `SQLAlchemySyncConfig` accept `connection_string`, `session_config`, `engine_config`, `commit_mode` (`"manual"` default; see [commit-modes.md](commit-modes.md)), `bind_key` (see [multi-database.md](multi-database.md)), and `create_all=False`.
- When using `Depends(alchemy.provide_service(...))`, the generator owns commit/rollback/close during teardown and marks the request generator-managed so the middleware defers cleanup.

## Session and Service Injection

- `alchemy.provide_session(key=None)` returns a `(request: Request) -> AsyncSession` dependency (use `provide_sync_session()` for sync configs). Pass `bind_key` as `key` for secondary databases.
- `alchemy.provide_service(ServiceCls, ...)` supports CRUD services, `*RepositoryReadService`, `*QueryService`, and `ServiceGroup` (`1.13+`). Passing repository-only kwargs (`statement`, `error_messages`, `load`, `execution_options`, `uniquify`, `count_with_window_function`) for a `QueryService` raises `ImproperConfigurationError`.

```python
from typing import Annotated
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

DatabaseSession = Annotated[AsyncSession, Depends(alchemy.provide_session())]
ReportingSession = Annotated[AsyncSession, Depends(alchemy.provide_session("reporting"))]
Orders = Annotated[
    OrderService,
    Depends(
        alchemy.provide_service(OrderService, load=[OrderModel.customer], execution_options={"populate_existing": True})
    ),
]
```

## Filters and Pagination

`alchemy.provide_filters(config)` accepts a `FilterConfig` TypedDict (see full key table in [filters.md](filters.md)) and returns a `list[FilterTypes]` dependency covering `id_filter`, `pagination_type` (`"limit_offset"` / `"cursor"`), `pagination_max_size`, `pagination_cursor_secret` / `ttl` / `encrypted`, `search` / `search_ignore_case` / `search_escape_wildcards`, `sort_field` / `sort_fields` / `sort_order` / `sort_nulls`, `filter_fields`, `created_at`, `updated_at`, `in_fields`, `not_in_fields`, `boolean_fields`, `choice_fields`, and `alias_generator`.

## Migrations and CLI

- **FastAPI CLI (`fastapi dev` / `fastapi run`)**: call `assign_cli_group(app)` so Typer-native `database` and `db` commands forward to the Click migration group (required on Typer 0.26+; do not attach Click groups directly to Typer).
- **Standalone Click entry point**: attach `register_database_commands(app)` from `advanced_alchemy.extensions.fastapi.cli`.
- Commands use Advanced Alchemy names (`make-migrations`, `show-current-revision`, `init`, `upgrade`, `downgrade`, `history`, `stamp`, `shell`). See [migrations.md](migrations.md).

## End-to-End Example

```python
from typing import Annotated
from uuid import UUID

from advanced_alchemy import filters
from advanced_alchemy.base import UUIDBase
from advanced_alchemy.extensions.fastapi import (
    AdvancedAlchemy,
    AsyncSessionConfig,
    SQLAlchemyAsyncConfig,
    assign_cli_group,
)
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from advanced_alchemy.service import OffsetPagination, SQLAlchemyAsyncRepositoryService
from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Mapped, mapped_column


class OrderModel(UUIDBase):
    __tablename__ = "order"
    customer_email: Mapped[str] = mapped_column()
    total_cents: Mapped[int] = mapped_column()


class OrderService(SQLAlchemyAsyncRepositoryService[OrderModel]):
    class Repo(SQLAlchemyAsyncRepository[OrderModel]):
        model_type = OrderModel

    repository_type = Repo


class Order(BaseModel):
    id: UUID | None = None
    customer_email: str
    total_cents: int


class OrderCreate(BaseModel):
    customer_email: str
    total_cents: int


class OrderUpdate(BaseModel):
    customer_email: str | None = None
    total_cents: int | None = None


alchemy_config = SQLAlchemyAsyncConfig(
    connection_string="postgresql+asyncpg://app:app@localhost:5432/orders",
    session_config=AsyncSessionConfig(expire_on_commit=False),
    commit_mode="autocommit",
    create_all=True,
)
app = FastAPI()
alchemy = AdvancedAlchemy(config=alchemy_config, app=app)
assign_cli_group(app)

router = APIRouter()
Orders = Annotated[OrderService, Depends(alchemy.provide_service(OrderService))]


@router.get("/orders")
async def list_orders(
    orders: Orders,
    applied_filters: Annotated[
        list[filters.FilterTypes],
        Depends(
            alchemy.provide_filters(
                {
                    "id_filter": UUID,
                    "pagination_type": "limit_offset",
                    "search": "customer_email",
                    "search_ignore_case": True,
                    "sort_field": "created_at",
                    "sort_order": "desc",
                }
            )
        ),
    ],
) -> OffsetPagination[Order]:
    rows, total = await orders.get_many_and_count(*applied_filters)
    return orders.to_schema(rows, total, filters=applied_filters, schema_type=Order)


@router.post("/orders")
async def create_order(orders: Orders, data: OrderCreate) -> Order:
    return orders.to_schema(await orders.create(data), schema_type=Order)


@router.patch("/orders/{order_id}")
async def update_order(orders: Orders, order_id: UUID, data: OrderUpdate) -> Order:
    return orders.to_schema(await orders.update(data, item_id=order_id), schema_type=Order)


@router.delete("/orders/{order_id}")
async def delete_order(orders: Orders, order_id: UUID) -> None:
    await orders.delete(order_id)


app.include_router(router)
```

For multi-database lookups, see [multi-database.md](multi-database.md); for ASGI substrate details, see [starlette-integration.md](starlette-integration.md).
