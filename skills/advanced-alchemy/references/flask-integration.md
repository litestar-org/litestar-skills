# Flask Integration

- [Setup and Lifecycle](#setup-and-lifecycle)
- [Application Factory and Blueprints](#application-factory-and-blueprints)
- [Service Layer (`FlaskServiceMixin`) and Filters](#service-layer-flaskservicemixin-and-filters)
- [Migrations and Async Portal](#migrations-and-async-portal)

Install `pip install 'advanced-alchemy[flask]'` plus a driver (`psycopg[binary]` for sync PostgreSQL, `asyncpg` / `aiosqlite` for async-via-portal).

## Setup and Lifecycle

`AdvancedAlchemy(config, app)` in `advanced_alchemy.extensions.flask`:

- Lazily creates request-scoped sessions on `flask.g` (`advanced_alchemy_session_<bind_key>`) via `alchemy.get_sync_session(bind_key)` / `get_async_session(bind_key)` / `get_session(bind_key)`.
- Registers `app.teardown_appcontext` to close every session on `g`.
- Registers `app.after_request` to commit on 2xx (or 2xx/3xx for `"autocommit_include_redirect"`) when `commit_mode != "manual"`. See [commit-modes.md](commit-modes.md).
- Adds the `database` Click group to `app.cli`.
- Stores itself at `app.extensions["advanced_alchemy"]`.

## Application Factory and Blueprints

Construct `alchemy = AdvancedAlchemy(sync_config)` at module scope and call `alchemy.init_app(app)` inside `create_app()`. Calling `init_app()` twice on the same app raises `ImproperConfigurationError`; in tests, instantiate a fresh `AdvancedAlchemy(...)` per app.

Inside blueprints, look up `current_app.extensions["advanced_alchemy"].get_sync_session()` to avoid circular imports.

## Service Layer (`FlaskServiceMixin`) and Filters

Mix `FlaskServiceMixin` into `SQLAlchemySyncRepositoryService` to gain `.jsonify(payload)`, returning a `flask.Response` encoded with the extension's JSON serializer. Flask has no filter aggregator — parse `request.args` into `advanced_alchemy.filters` instances directly.

```python
from uuid import UUID

from advanced_alchemy import filters
from advanced_alchemy.base import UUIDBase
from advanced_alchemy.extensions.flask import AdvancedAlchemy, FlaskServiceMixin, SQLAlchemySyncConfig
from advanced_alchemy.repository import SQLAlchemySyncRepository
from advanced_alchemy.service import SQLAlchemySyncRepositoryService
from flask import Flask, request
from msgspec import Struct
from sqlalchemy.orm import Mapped, mapped_column


class OrderModel(UUIDBase):
    __tablename__ = "order"
    customer_email: Mapped[str] = mapped_column()
    total_cents: Mapped[int] = mapped_column()


class OrderSchema(Struct):
    customer_email: str
    total_cents: int
    id: UUID | None = None


class OrderService(SQLAlchemySyncRepositoryService[OrderModel], FlaskServiceMixin):
    class Repo(SQLAlchemySyncRepository[OrderModel]):
        model_type = OrderModel

    repository_type = Repo


app = Flask(__name__)
alchemy = AdvancedAlchemy(
    SQLAlchemySyncConfig(
        connection_string="postgresql+psycopg://app:app@localhost:5432/orders",
        commit_mode="autocommit",
        create_all=True,
    ),
    app,
)


@app.route("/orders", methods=["GET"])
def list_orders():
    page = request.args.get("currentPage", 1, type=int)
    size = request.args.get("pageSize", 20, type=int)
    search = request.args.get("searchString")
    applied: list[filters.FilterTypes] = [filters.LimitOffsetFilter(limit=size, offset=size * (page - 1))]
    if search:
        applied.append(filters.SearchFilter(field_name={"customer_email"}, value=search, ignore_case=True))
    svc = OrderService(session=alchemy.get_sync_session())
    rows, total = svc.get_many_and_count(*applied)
    return svc.jsonify(svc.to_schema(rows, total, filters=applied, schema_type=OrderSchema))


@app.route("/orders", methods=["POST"])
def create_order():
    svc = OrderService(session=alchemy.get_sync_session())
    return svc.jsonify(svc.to_schema(svc.create(request.get_json()), schema_type=OrderSchema))
```

## Migrations and Async Portal

- CLI (with `FLASK_APP` set): `flask database init`, `make-migrations -m "..."`, `upgrade head`, `downgrade -1`, `history`, `show-current-revision`. See [migrations.md](migrations.md).
- **Async via portal**: When registered with `SQLAlchemyAsyncConfig`, `init_app()` starts a background `PortalProvider` thread owning an event loop (`alchemy.portal`). Call async operations via `alchemy.portal.call(session.execute, select(OrderModel))`. Avoid the portal overhead if your app is fully sync, and let `after_request` drive commit/rollback unless `commit_mode="manual"`.
- Multi-database setups accept a sequence of configs with unique `bind_key` values; see [multi-database.md](multi-database.md).
