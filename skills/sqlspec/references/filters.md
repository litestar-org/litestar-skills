# Filter & Pagination System

- [Built-In Filters](#built-in-filters)
- [Pagination Results](#pagination-results)
- [`apply_filter()` & Driver Forwarding](#apply_filter--driver-forwarding)
- [Litestar & FastAPI `create_filter_dependencies`](#litestar--fastapi-create_filter_dependencies)

## Built-In Filters

```python
from datetime import datetime
from sqlspec.core import CursorFilter, CursorKey, normalize_cursor_keys
from sqlspec.core.filters import (
    AnyCollectionFilter,
    BeforeAfterFilter,
    BooleanFilter,
    ChoicesFilter,
    InCollectionFilter,
    LimitOffsetFilter,
    NotAnyCollectionFilter,
    NotInCollectionFilter,
    NotInSearchFilter,
    NotNullFilter,
    NullFilter,
    OnBeforeAfterFilter,
    OrderByFilter,
    SearchFilter,
)

limit_offset = LimitOffsetFilter(limit=20, offset=40)
cursor = CursorFilter(
    cursor=request_token,
    limit=25,
    keys=normalize_cursor_keys([CursorKey("created_at", sort_order="desc"), "id"]),
    secret=cursor_secret,
)
order = OrderByFilter(field_name="created_at", sort_order="desc", nulls="last")
search = SearchFilter(field_name={"name", "email"}, value="alice", ignore_case=True)
not_search = NotInSearchFilter(field_name="email", value="spam.example", ignore_case=True)
exclusive = BeforeAfterFilter(field_name="created_at", before=datetime(2025, 12, 31), after=datetime(2025, 1, 1))
inclusive = OnBeforeAfterFilter(
    field_name="created_at", on_or_before=datetime(2025, 12, 31), on_or_after=datetime(2025, 1, 1)
)
in_f = InCollectionFilter(field_name="status", values=["active", "pending"])
not_in_f = NotInCollectionFilter(field_name="status", values=["deleted"])
any_f = AnyCollectionFilter(field_name="tag_id", values=[10, 20])
not_any_f = NotAnyCollectionFilter(field_name="tag_id", values=[99])
is_null = NullFilter(field_name="archived_at")
not_null = NotNullFilter(field_name="verified_at")
is_active = BooleanFilter(field_name="is_active", value=True)
tier = ChoicesFilter(field_name="tier", values=("free", "pro", "enterprise"))
```

The final `CursorKey` must uniquely identify each row (e.g., `"id"`). Invalid/tampered cursors raise `InvalidCursorError` (HTTP 400 in Litestar/FastAPI providers).

## Pagination Results

`service.paginate()` returns `Pagination[T]` (`OffsetPagination[T] | CursorPagination[T]`):

- `OffsetPagination[T]`: `items: list[T]`, `total: int`, `limit: int`, `offset: int`.
- `CursorPagination[T]`: `items: Sequence[T]`, `limit: int`, `next_cursor: str | None`, `previous_cursor: str | None`, `has_next: bool`, `has_previous: bool`.

## `apply_filter()` & Driver Forwarding

`apply_filter(stmt, flt)` applies one filter to a `SQL` statement or builder; chain calls or pass filters positionally to driver methods:

```python
from sqlspec import sql
from sqlspec.core.filters import apply_filter

stmt = sql.select("*").from_("users")
for flt in filters:
    stmt = apply_filter(stmt, flt)
rows, total = await db_session.select_with_total(sql.select("*").from_("users"), *filters, schema_type=User)
```

For joined queries with overlapping column names (`id`, `name`, `created_at`), wrap in a derived subquery (`sql.select("*").from_(joined, alias="base").to_statement()`) before applying filters.

## Litestar & FastAPI `create_filter_dependencies`

```python
from litestar import get
from litestar.di import NamedDependency
from litestar.params import SkipValidation
from sqlspec.adapters.asyncpg import AsyncpgDriver
from sqlspec.core import CursorKey, CursorPagination, FilterTypes, OffsetPagination
from sqlspec.extensions.litestar.providers import ChoiceField, FieldNameType, create_filter_dependencies
from sqlspec.service import SQLSpecAsyncService

offset_deps = create_filter_dependencies(
    {
        "pagination_type": "limit_offset",
        "pagination_size": 20,
        "pagination_max_size": 200,
        "sort_field": {"created_at", "name"},
        "sort_field_aliases": {"created": "created_at"},
        "sort_field_camelize": True,
        "sort_order": "desc",
        "search": "name,email",
        "search_ignore_case": True,
        "search_escape_wildcards": True,
        "boolean_fields": ["is_active"],
        "choice_fields": [ChoiceField("tier", ("free", "pro", "enterprise"))],
        "in_fields": [FieldNameType("status", str)],
    }
)
cursor_deps = create_filter_dependencies(
    {
        "pagination_type": "cursor",
        "pagination_cursor_keys": [CursorKey("created_at", sort_order="desc"), "id"],
        "pagination_cursor_secret": "app-cursor-signing-secret",
        "pagination_cursor_ttl": 3600,
        "pagination_cursor_encrypted": False,
        "pagination_size": 25,
    }
)


@get("/users", dependencies=offset_deps)
async def list_users(
    db_session: NamedDependency[AsyncpgDriver],
    filters: NamedDependency[SkipValidation[list[FilterTypes]]],
) -> OffsetPagination[User]:
    return await SQLSpecAsyncService(db_session).paginate_limit_offset(
        sql.select("*").from_("users"), *filters, schema_type=User
    )
```

Extracted query params: `?currentPage=&pageSize=` (`pagination_max_size` default `1000`), `?cursor=&pageSize=`, `?orderBy=&sortOrder=`, `?searchString=&searchIgnoreCase=`, `?createdBefore=&createdAfter=`, `?ids=`. FastAPI equivalent: `db_plugin.provide_filters(FilterConfig(...))` (see [fastapi-integration.md](fastapi-integration.md)).
