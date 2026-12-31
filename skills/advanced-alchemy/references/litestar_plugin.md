# Litestar Integration

- [Plugin and Engine Setup](#plugin-and-engine-setup)
- [SQLAlchemy DTOs](#sqlalchemy-dtos)
- [Service and Filter Providers](#service-and-filter-providers)
- [Session Lifecycle and Exception Handling](#session-lifecycle-and-exception-handling)
- [Dishka Integration](#dishka-integration)
- [Multiple Databases](#multiple-databases)
- [Server-Side Session Backend and Store](#server-side-session-backend-and-store)

## Plugin and Engine Setup

`SQLAlchemyPlugin` bundles `SQLAlchemyInitPlugin` (engine/session lifecycle, DI, `litestar database` CLI) and `SQLAlchemySerializationPlugin` (type encoders, `SQLAlchemyDTO`, picklable/deepcopy-safe in `1.13+`).

```python
from advanced_alchemy.extensions.litestar import (
    AlembicAsyncConfig,
    AsyncSessionConfig,
    EngineConfig,
    SQLAlchemyAsyncConfig,
    SQLAlchemyPlugin,
)
from litestar import Litestar
from litestar.serialization import decode_json, encode_json

db_config = SQLAlchemyAsyncConfig(
    connection_string="postgresql+asyncpg://user:pass@localhost:5432/mydb",
    before_send_handler="autocommit",
    session_config=AsyncSessionConfig(expire_on_commit=False),
    engine_config=EngineConfig(
        pool_size=20,
        max_overflow=10,
        pool_timeout=30,
        pool_recycle=300,
        json_serializer=encode_json,
        json_deserializer=decode_json,
    ),
    alembic_config=AlembicAsyncConfig(
        version_table_name="ddl_version",
        script_config="app/db/migrations/alembic.ini",
        script_location="app/db/migrations",
    ),
)

app = Litestar(route_handlers=[...], plugins=[SQLAlchemyPlugin(config=db_config)])
```

Pass `engine_instance=engine` when constructing a custom engine (e.g. for `"connect"` listeners).

## SQLAlchemy DTOs

```python
from advanced_alchemy.extensions.litestar import SQLAlchemyDTO, SQLAlchemyDTOConfig


class UserReadDTO(SQLAlchemyDTO[User]):
    config = SQLAlchemyDTOConfig(
        exclude={"hashed_password", "totp_secret"},
        rename_fields={"team_id": "teamId"},
        rename_strategy="camel",
    )


class UserCreateDTO(SQLAlchemyDTO[User]):
    config = SQLAlchemyDTOConfig(include={"email", "name", "username"})


class UserUpdateDTO(SQLAlchemyDTO[User]):
    config = SQLAlchemyDTOConfig(include={"name", "username"}, partial=True)
```

In `1.13+`, annotated DTO descriptors/properties default to `Mark.READ_ONLY` when `mark` is omitted.

## Service and Filter Providers

Prefer `create_service_provider`, `create_service_dependencies`, and `create_filter_dependencies` from `advanced_alchemy.extensions.litestar.providers` over custom `AsyncGenerator` boilerplate.

All three support CRUD services, `*RepositoryReadService`, `*QueryService`, and `ServiceGroup` (`1.13+`). Passing repository-only kwargs (`statement`, `error_messages`, `load`, `execution_options`, `uniquify`, `count_with_window_function`) to a `QueryService` raises `ImproperConfigurationError`.

```python
from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.extensions.litestar.providers import (
    create_service_dependencies,
    create_service_provider,
)
from advanced_alchemy.service import schema_dump
from litestar import Controller, delete, get, patch, post
from litestar.di import NamedDependency
from litestar.params import SkipValidation
from sqlalchemy.orm import joinedload, selectinload

if TYPE_CHECKING:
    from advanced_alchemy.filters import FilterTypes
    from advanced_alchemy.service import OffsetPagination

provide_users_service = create_service_provider(
    UserService,
    config=db_config,
    load=[selectinload(User.roles).options(joinedload(UserRole.role, innerjoin=True))],
    error_messages={"duplicate_key": "This user already exists."},
    execution_options={"populate_existing": True},
)


class TagController(Controller):
    path = "/api/tags"
    dependencies = create_service_dependencies(
        TagService,
        key="tags_service",
        load=[Tag.projects],
        filters={
            "id_filter": UUID,
            "search": {"name", "slug"},
            "search_ignore_case": True,
            "sort_field": "name",
            "pagination_type": "limit_offset",
            "pagination_size": 20,
        },
    )

    @get(path="/")
    async def list_tags(
        self,
        tags_service: TagService,
        filters: NamedDependency[SkipValidation[list[FilterTypes]]],
    ) -> OffsetPagination[TagSchema]:
        rows, total = await tags_service.get_many_and_count(*filters)
        return tags_service.to_schema(rows, total, filters=filters, schema_type=TagSchema)

    @post(path="/")
    async def create_tag(self, tags_service: TagService, data: TagCreate) -> TagSchema:
        return tags_service.to_schema(await tags_service.create(data), schema_type=TagSchema)

    @patch(path="/{tag_id:uuid}")
    async def update_tag(self, tags_service: TagService, data: TagUpdate, tag_id: UUID) -> TagSchema:
        return tags_service.to_schema(
            await tags_service.update(schema_dump(data, exclude_unset=True), item_id=tag_id),
            schema_type=TagSchema,
        )

    @delete(path="/{tag_id:uuid}")
    async def delete_tag(self, tags_service: TagService, tag_id: UUID) -> None:
        await tags_service.delete(tag_id)
```

When using `from __future__ import annotations` with `FilterTypes` / `OffsetPagination` inside `if TYPE_CHECKING:`, add them to `Litestar(signature_namespace={...})`.

## Session Lifecycle and Exception Handling

- One `AsyncSession` per request (injected as `db_session`). Do not close it manually.
- `before_send_handler`: unset (close-only; commit manually), `"autocommit"` (commit 2xx), `"autocommit_include_redirects"` (commit 2xx/3xx), or `async_autocommit_handler_maker(extra_commit_statuses=..., extra_rollback_statuses=...)`. Failed autocommits log at `ERROR`, roll back, close, and re-raise (`1.13+`).
- Default exception handler (`set_default_exception_handler=True`) maps `RepositoryError` to `exception_to_http_response`: `NotFoundError` -> 404, `DuplicateKeyError` / `IntegrityError` / `ForeignKeyError` -> 409, other `RepositoryError` subclasses (including non-integrity `StatementError` subclasses in `1.13+`) -> 500.
- **Status-code key gotcha (`1.13+`)**: `SQLAlchemyInitPlugin.on_app_init` registers `{RepositoryError: exception_to_http_response}` even when integer status keys (like `500`) are present. Set `set_default_exception_handler=False` or register a custom `RepositoryError` handler to override.
- Deprecated short filter aliases in `advanced_alchemy.extensions.litestar.filters` (`BeforeAfter`, `OnBeforeAfter`, `CollectionFilter`, `LimitOffset`, `OrderBy`) emit `DeprecationWarning` on every access.

## Dishka Integration

Keep `SQLAlchemyPlugin(config=db_config)` registered for lifecycle, type encoders, and CLI, and resolve the request-scoped session inside a `Scope.REQUEST` provider via `db_config.provide_session(request.app.state, request.scope)`:

```python
from dishka import Provider, Scope, from_context, provide
from litestar import Request
from sqlalchemy.ext.asyncio import AsyncSession


class DatabaseProvider(Provider):
    scope = Scope.REQUEST
    request = from_context(provides=Request, scope=Scope.REQUEST)

    @provide
    def provide_session(self, request: Request) -> AsyncSession:
        return db_config.provide_session(request.app.state, request.scope)

    @provide
    def provide_user_service(self, session: AsyncSession) -> UserService:
        return UserService(session=session)
```

## Multiple Databases

Pass `SQLAlchemyPlugin(config=[primary_config, analytics_config])` with unique `bind_key`, `session_dependency_key`, and `engine_dependency_key` values. `bind_key` selects metadata and CLI config; it does not inject the session automatically. See [multi-database.md](multi-database.md).

## Server-Side Session Backend and Store

- **Preferred**: `SQLAlchemyStore` + `StoreModelMixin` (`advanced_alchemy.extensions.litestar.store`), registered under `stores={"sessions": store}`.
- **Direct middleware**: `SQLAlchemyAsyncSessionBackend` / `SQLAlchemySyncSessionBackend` + `SessionModelMixin` (`advanced_alchemy.extensions.litestar.session`), wired via `middleware=[partial(SessionMiddleware, backend=session_backend)]`. Do **not** use `session_backend.config.middleware` (it installs Litestar's built-in backend instead).

```python
from functools import partial
from advanced_alchemy.extensions.litestar import SQLAlchemyAsyncConfig, SQLAlchemyPlugin
from advanced_alchemy.extensions.litestar.session import SQLAlchemyAsyncSessionBackend, SessionModelMixin
from litestar import Litestar
from litestar.middleware.session import SessionMiddleware
from litestar.middleware.session.server_side import ServerSideSessionConfig


class AppSession(SessionModelMixin):
    __tablename__ = "app_session"


session_backend = SQLAlchemyAsyncSessionBackend(
    config=ServerSideSessionConfig(max_age=3600),
    alchemy_config=db_config,
    model=AppSession,
)
app = Litestar(
    route_handlers=[],
    plugins=[SQLAlchemyPlugin(config=db_config)],
    middleware=[partial(SessionMiddleware, backend=session_backend)],
)
```

Key caveats:

- Both mixins are `__abstract__ = True`: subclass with a concrete `__tablename__`, import before autogenerate, and run `litestar database make-migrations`.
- **`1.13+` upgrade note**: `StoreModelMixin.expires_at` and `SessionModelMixin.expires_at` are now nullable (`datetime | None`, `nullable=True`) so non-expiring entries store `NULL`, and `is_expired` treats exact expiration timestamps (`now >= expires_at`) as expired. Alter existing `NOT NULL` columns before storing non-expiring entries.
- Expiry GC is manual: schedule `await backend.delete_expired()` (e.g., via `litestar-saq` or `litestar-queues`); `get()` deletes an expired row on read.
- Session IDs are generated by Litestar and truncated to 255 chars; PostgreSQL uses `ON CONFLICT` (not `MERGE`), Oracle uses `MERGE`.
