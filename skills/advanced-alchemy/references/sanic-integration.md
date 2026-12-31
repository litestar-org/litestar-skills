# Sanic Integration

- [Entry Point and `sanic-ext` Setup](#entry-point-and-sanic-ext-setup)
- [Lifecycle and Cleanup (`1.13+`)](#lifecycle-and-cleanup-113)
- [Session, Service, and Filter Usage](#session-service-and-filter-usage)
- [Migrations and Multi-Database](#migrations-and-multi-database)

Install `pip install 'advanced-alchemy[sanic]'` (includes `sanic_ext`) plus your async DB driver.

## Entry Point and `sanic-ext` Setup

Sanic uses different keyword arguments than every other framework:

- **Use** `AdvancedAlchemy(sqlalchemy_config=..., sanic_app=app)` (or `alchemy = AdvancedAlchemy(sqlalchemy_config=...)` followed by `alchemy.register(app)`).
- Do **not** pass `config=` or `app=` — those raise `TypeError: unexpected keyword argument 'config'`.

`register()` registers the extension via `sanic_ext`'s `Extend.register(self)`.

## Lifecycle and Cleanup (`1.13+`)

1. **`before_server_start`**: Creates engine (stored on `app.ctx.<engine_key>`), creates session maker, and registers `AsyncSession` / `AsyncEngine` / `async_sessionmaker[AsyncSession]` with `sanic-ext`.
2. **Request access**: Lazily creates and caches a real `AsyncSession` (or `Session`) on `request.ctx.<session_key>` (calling `reset_routing_context()`) rather than storing an un-entered context manager (`1.13+`).
3. **`response` middleware & `http.lifecycle.complete`**: Commits or rolls back per `commit_mode` (see [commit-modes.md](commit-modes.md)), propagates autocommit failures as HTTP 500 with rollback and `ERROR` logging (`1.13+`), closes the session, and deletes the `request.ctx` attribute so streaming, WebSocket, and disconnected requests always clean up.
4. **`after_server_stop`**: Disposes engines (including routing makers) and clears `app.ctx` keys.

Prefer `SQLAlchemyAsyncConfig`; `SQLAlchemySyncConfig` runs commit/rollback/close via `run_in_executor`.

## Session, Service, and Filter Usage

Retrieve the session via `alchemy.get_async_session(request)` or inject `session: AsyncSession` via `sanic-ext` (register extra session types with `alchemy.add_session_dependency(...)` after `register(app)`). Sanic has no `provide_service()` or filter aggregator — construct services and `advanced_alchemy.filters` directly:

```python
from advanced_alchemy import filters
from advanced_alchemy.base import UUIDBase
from advanced_alchemy.extensions.sanic import AdvancedAlchemy, AsyncSessionConfig, SQLAlchemyAsyncConfig
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from advanced_alchemy.service import SQLAlchemyAsyncRepositoryService
from sanic import Request, Sanic, json
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column


class OrderModel(UUIDBase):
    __tablename__ = "order"
    customer_email: Mapped[str] = mapped_column()
    total_cents: Mapped[int] = mapped_column()


class OrderService(SQLAlchemyAsyncRepositoryService[OrderModel]):
    class Repo(SQLAlchemyAsyncRepository[OrderModel]):
        model_type = OrderModel

    repository_type = Repo


alchemy_config = SQLAlchemyAsyncConfig(
    connection_string="postgresql+asyncpg://app:app@localhost:5432/orders",
    session_config=AsyncSessionConfig(expire_on_commit=False),
    commit_mode="autocommit",
)
app = Sanic("orders-service")
alchemy = AdvancedAlchemy(sqlalchemy_config=alchemy_config, sanic_app=app)


@app.get("/orders")
async def list_orders(request: Request, session: AsyncSession):
    page = int(request.args.get("currentPage", "1"))
    size = int(request.args.get("pageSize", "20"))
    applied: list[filters.FilterTypes] = [filters.LimitOffsetFilter(limit=size, offset=size * (page - 1))]
    rows, total = await OrderService(session=session).get_many_and_count(*applied)
    return json({"total": total, "items": [{"id": str(r.id)} for r in rows]})


@app.post("/orders")
async def create_order(request: Request):
    obj = await OrderService(session=alchemy.get_async_session(request)).create(request.json)
    return json({"id": str(obj.id)})
```

## Migrations and Multi-Database

- No Sanic CLI shim is shipped; run migrations via the standalone `alchemy` CLI (see [migrations.md](migrations.md)).
- For multiple databases, pass `sqlalchemy_config=[primary, analytics]` with unique `bind_key` values (see [multi-database.md](multi-database.md)).
