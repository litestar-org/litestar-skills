# Filters and Pagination (`advanced-alchemy`, `sqlspec`, Raw SQLAlchemy)

Contents:

- [Symbol Matrix](#symbol-matrix)
- [Branch A: `advanced-alchemy`](#branch-a-advanced-alchemy)
- [Branch B: `sqlspec` (Offset and Cursor)](#branch-b-sqlspec-offset-and-cursor)
- [Branch C: Raw SQLAlchemy](#branch-c-raw-sqlalchemy)

Never hand-roll `limit` / `offset` math in route handlers. Always wrap injected `list[FilterTypes]` in `NamedDependency[SkipValidation[list[FilterTypes]]]` so Litestar does not run union validation (`500`) on provider-built filter instances.

## Symbol Matrix

Do not mix filter imports across libraries:

| Concern | `advanced-alchemy` | `sqlspec` |
| --- | --- | --- |
| Filter union | `advanced_alchemy.filters.FilterTypes` | `sqlspec.core.FilterTypes` |
| Limit / offset | `LimitOffsetFilter` | `LimitOffsetFilter` |
| Cursor / keyset | `CursorFilter`, `CursorKey` | `CursorFilter`, `CursorKey`, `CursorKeys` |
| Sort / search / date | `OrderByFilter`, `SearchFilter`, `NotInSearchFilter`, `BeforeAfterFilter`, `OnBeforeAfterFilter` | Same names in `sqlspec.core` |
| Collection / bool / choice / null | `InCollectionFilter`, `NotInCollectionFilter`, `BooleanFilter`, `ChoicesFilter`, `NullFilter`, `NotNullFilter`, `RelationshipFilter`, `FilterSet[Model]` | Same names + `AnyCollectionFilter`, `NotAnyCollectionFilter` |
| Envelopes | `advanced_alchemy.service.OffsetPagination[T]`, `CursorPagination[T]` | `sqlspec.core.OffsetPagination[T]`, `CursorPagination[T]` |
| Litestar DI factory | `advanced_alchemy.extensions.litestar.providers.{create_service_dependencies, create_filter_dependencies}` | `sqlspec.extensions.litestar.providers.create_filter_dependencies` |

## Branch A: `advanced-alchemy`

```python
from __future__ import annotations

from uuid import UUID

from advanced_alchemy.extensions.litestar.providers import ChoiceField, FieldNameType, create_service_dependencies
from advanced_alchemy.filters import FilterTypes
from advanced_alchemy.service import OffsetPagination
from litestar import Controller, get
from litestar.di import NamedDependency
from litestar.params import SkipValidation


class UserController(Controller):
    path = "/api/users"
    dependencies = create_service_dependencies(
        UserService,
        key="users_service",
        filters={
            "id_filter": UUID,
            "id_field": "id",
            "pagination_type": "limit_offset",
            "pagination_size": 20,
            "pagination_max_size": 200,
            "search": "name,email",
            "search_ignore_case": True,
            "sort_field": "created_at",
            "sort_order": "desc",
            "created_at": True,
            "updated_at": True,
            "boolean_fields": "is_active",
            "in_fields": [FieldNameType(name="role_id", type_hint=UUID)],
            "choice_fields": [ChoiceField(name="status", choices=("active", "suspended"))],
        },
    )

    @get("/")
    async def list_users(
        self,
        users_service: NamedDependency[UserService],
        filters: NamedDependency[SkipValidation[list[FilterTypes]]],
    ) -> OffsetPagination[User]:
        rows, total = await users_service.get_many_and_count(*filters)
        return users_service.to_schema(rows, total, filters=filters, schema_type=User)
```

Shared `FilterConfig` keys: `id_filter` (`?ids=`), `id_field`, `pagination_type` (`"limit_offset"` | `"cursor"`), `pagination_size`, `pagination_max_size`, `pagination_cursor_secret`, `pagination_cursor_ttl`, `pagination_cursor_encrypted` (AES-256-GCM), `filter_fields`/`sort_fields`, `search`/`search_ignore_case` (`?searchString=`), `sort_field`/`sort_order` (`?orderBy=&sortOrder=`), `created_at`/`updated_at` (`?createdBefore=&createdAfter=`), `in_fields`/`not_in_fields`, `boolean_fields`, `choice_fields`. Customize DI key names via `DependencyDefaults`.

`OffsetPagination[T]` returns `{"items": [...], "limit": 20, "offset": 0, "total": 137}`; clients pass `?currentPage=2&pageSize=20`.

## Branch B: `sqlspec` (Offset and Cursor)

Additional `sqlspec` `FilterConfig` keys: `cursor_keys` (`tuple[CursorKey, ...]`), `cursor_secret` (HMAC-SHA256 signing), `pagination_max_size` (default `1000`), `sort_field_aliases`, `sort_field_camelize` (default `True`), `null_fields`, `not_null_fields`. Always include a unique tie-breaker column (e.g., `id`) as the final `CursorKey`.

```python
from __future__ import annotations

from litestar import Controller, get
from litestar.di import NamedDependency, Provide
from litestar.params import SkipValidation
from sqlspec import sql
from sqlspec.adapters.asyncpg import AsyncpgDriver
from sqlspec.core import CursorKey, CursorPagination, FilterTypes
from sqlspec.extensions.litestar.providers import create_filter_dependencies
from sqlspec.service import SQLSpecAsyncService


class AuditEventService(SQLSpecAsyncService):
    async def list_events(self, *filters: FilterTypes) -> CursorPagination[AuditEvent]:
        stmt = sql.select("id", "action", "created_at").from_("audit_events")
        return await self.paginate_cursor(stmt, *filters, schema_type=AuditEvent)


async def provide_audit_service(db_session: NamedDependency[AsyncpgDriver]) -> AuditEventService:
    return AuditEventService(db_session)


class AuditEventController(Controller):
    path = "/api/audit-events"
    dependencies = {
        "events_service": Provide(provide_audit_service),
        **create_filter_dependencies(
            {
                "pagination_type": "cursor",
                "pagination_size": 50,
                "pagination_max_size": 250,
                "cursor_keys": (
                    CursorKey(field_name="created_at", sort_order="desc"),
                    CursorKey(field_name="id", sort_order="desc"),
                ),
                "cursor_secret": get_settings().app.SECRET_KEY,
            }
        ),
    }

    @get("/")
    async def list_events(
        self,
        events_service: NamedDependency[AuditEventService],
        filters: NamedDependency[SkipValidation[list[FilterTypes]]],
    ) -> CursorPagination[AuditEvent]:
        return await events_service.list_events(*filters)
```

`CursorPagination[T]` returns `{"items": [...], "limit": 50, "next_cursor": "...", "previous_cursor": null, "has_next": true, "has_previous": false}`. For offset pagination, set `"pagination_type": "limit_offset"` and call `self.paginate_limit_offset(stmt, *filters, schema_type=...)` (or `self.paginate(...)` to auto-dispatch). In background jobs/CLI, pass filter objects (`InCollectionFilter`, `SearchFilter`, `OrderByFilter`, `LimitOffsetFilter`) positionally.

## Branch C: Raw SQLAlchemy

Wrap `.limit()`/`.offset()` and `select(func.count())` inside a service returning a `msgspec.Struct` envelope (`items`, `limit`, `offset`, `total`). Consider `advanced-alchemy` or `sqlspec` once pagination spans multiple controllers.

See [services-and-repos.md](services-and-repos.md), [dtos.md](dtos.md), and sibling skills `advanced-alchemy` / `sqlspec`.
