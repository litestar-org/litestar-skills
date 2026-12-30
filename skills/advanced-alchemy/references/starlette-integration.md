# Starlette Integration

- [Setup and ASGI Middleware Lifecycle](#setup-and-asgi-middleware-lifecycle)
- [Session, Service, and Filter Usage](#session-service-and-filter-usage)
- [Migrations and Multi-Database](#migrations-and-multi-database)

Install `pip install 'advanced-alchemy[starlette]'` plus your SQLAlchemy driver. `advanced_alchemy.extensions.starlette.AdvancedAlchemy` is the base class subclassed by the FastAPI extension.

## Setup and ASGI Middleware Lifecycle

`AdvancedAlchemy(config=..., app=app)` (or `alchemy.init_app(app)`) wraps `app.router.lifespan_context` (startup creates engine and optional `create_all`; shutdown disposes engines via `dispose_session_maker_*`) and installs a pure-ASGI `SessionMiddleware` (not `BaseHTTPMiddleware`):

1. Lazily creates one session per request at `request.state.<session_key>` (namespaced, e.g. `advanced_alchemy_async_session_db_session`).
2. Intercepts `http.response.start` and commits non-generator-managed sessions **before** sending `http.response.start` (`1.13+`).
3. Commits or rolls back per `commit_mode` (`"manual"` default; see [commit-modes.md](commit-modes.md)). Failed autocommits log at `ERROR`, roll back, close, and re-raise (`1.13+`).
4. Closes the session and deletes the `request.state` attribute.

For `SQLAlchemySyncConfig`, commit/rollback/close run via `starlette.concurrency.run_in_threadpool`.

## Session, Service, and Filter Usage

Starlette has no built-in DI, service provider, or filter aggregator — retrieve the session with `alchemy.get_async_session(request)` (or `get_sync_session` / `get_session`), instantiate your service, and parse `request.query_params` into `advanced_alchemy.filters` objects:

```python
from advanced_alchemy.base import UUIDBase
from advanced_alchemy.extensions.starlette import AdvancedAlchemy, AsyncSessionConfig, SQLAlchemyAsyncConfig
from advanced_alchemy.filters import FilterTypes, LimitOffsetFilter, SearchFilter
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from advanced_alchemy.service import SQLAlchemyAsyncRepositoryService
from sqlalchemy.orm import Mapped, mapped_column
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route


class OrderModel(UUIDBase):
    __tablename__ = "order"
    customer_email: Mapped[str] = mapped_column()
    total_cents: Mapped[int] = mapped_column()


class OrderService(SQLAlchemyAsyncRepositoryService[OrderModel]):
    class Repo(SQLAlchemyAsyncRepository[OrderModel]):
        model_type = OrderModel

    repository_type = Repo


async def list_orders(request: Request) -> JSONResponse:
    svc = OrderService(session=alchemy.get_async_session(request))
    page = int(request.query_params.get("currentPage", 1))
    size = int(request.query_params.get("pageSize", 20))
    search = request.query_params.get("searchString")
    applied: list[FilterTypes] = [LimitOffsetFilter(limit=size, offset=size * (page - 1))]
    if search:
        applied.append(SearchFilter(field_name={"customer_email"}, value=search, ignore_case=True))
    rows, total = await svc.get_many_and_count(*applied)
    return JSONResponse({"items": [{"id": str(o.id), "total": o.total_cents} for o in rows], "total": total})


alchemy_config = SQLAlchemyAsyncConfig(
    connection_string="postgresql+asyncpg://app:app@localhost:5432/orders",
    session_config=AsyncSessionConfig(expire_on_commit=False),
    commit_mode="autocommit",
)
app = Starlette(routes=[Route("/orders", list_orders)])
alchemy = AdvancedAlchemy(config=alchemy_config, app=app)
```

## Migrations and Multi-Database

- No Starlette CLI shim is shipped; run Alembic with the standalone `alchemy` CLI (see [migrations.md](migrations.md)).
- For multiple databases, pass `config=[primary, analytics]` with unique `bind_key` values and call `alchemy.get_config(key)` / `alchemy.provide_session(key)` (see [multi-database.md](multi-database.md)).
