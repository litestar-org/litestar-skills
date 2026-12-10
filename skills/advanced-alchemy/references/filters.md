# Filter System

## Overview

Advanced Alchemy provides a composable filter and pagination system that integrates with the repository and service layers. Filters are passed as positional arguments to `get_many()` and `get_many_and_count()` methods.

```python
from advanced_alchemy.filters import (
    BeforeAfterFilter,
    BooleanFilter,
    ChoicesFilter,
    ComparisonFilter,
    CursorFilter,
    CursorKey,
    ExistsFilter,
    FilterGroup,
    FilterSet,
    FilterTypes,
    InCollectionFilter,
    LimitOffsetFilter,
    MultiFilter,
    NotExistsFilter,
    NotInCollectionFilter,
    NotInSearchFilter,
    NotNullFilter,
    NullFilter,
    OnBeforeAfterFilter,
    OrderByFilter,
    RelationshipFilter,
    SearchFilter,
)
from advanced_alchemy.service.pagination import CursorPagination, OffsetPagination
```

---

## FilterTypes

`FilterTypes` is the union type representing all valid filters (including `FilterSet[Any]`). Use it as the type annotation when accepting filters:

```python
from advanced_alchemy.filters import FilterTypes


async def list_items(self, *filters: FilterTypes) -> list[Model]:
    return await self.service.get_many(*filters)
```

---

## Built-in Filters

### Filtering by Primary Key

To filter by a list of primary key values, use `InCollectionFilter` with `field_name="id"` (generates an `IN` clause on the `id` column; `CollectionFilter` is a deprecated alias removed in 2.0).

```python
from advanced_alchemy.filters import InCollectionFilter

results = await service.get_many(
    InCollectionFilter(field_name="id", values=[id1, id2, id3]),
)
```

### InCollectionFilter

Filter where a column's value is in a given collection (`IN` clause on any field or dotted relationship attribute).

```python
from advanced_alchemy.filters import InCollectionFilter

results = await service.get_many(
    InCollectionFilter(field_name="status", values=["active", "pending"]),
)

results = await service.get_many(
    InCollectionFilter(field_name="team_id", values=[team1_id, team2_id]),
)
```

### NotInCollectionFilter

Inverse of `InCollectionFilter` — excludes rows where the field value is in the collection (`NOT IN`). With `prefer_any=True` (the default on `postgresql`, `cockroachdb`, and `duckdb`), it compiles `ALL(:values) != column` so multi-value exclusions drop every matching row.

```python
from advanced_alchemy.filters import NotInCollectionFilter

results = await service.get_many(
    NotInCollectionFilter(field_name="status", values=["archived", "deleted"]),
)
```

### SearchFilter

Text search on one or more columns using SQL `LIKE` / `ILIKE`.

```python
from advanced_alchemy.filters import SearchFilter

results = await service.get_many(
    SearchFilter(field_name="name", value="john", ignore_case=True),
)

results = await service.get_many(
    SearchFilter(
        field_name={"name", "email"},
        value="100%_acme",
        ignore_case=True,
        escape_wildcards=True,
    ),
)
```

- `field_name`: single column name (`str`) or `set[str]` (combines multiple columns with `OR`)
- `ignore_case=False` (default): uses case-sensitive `.like()`; set `ignore_case=True` for case-insensitive `.ilike()`
- `escape_wildcards=False` (default): when `True`, escapes `%`, `_`, and `/` via `escape_like_value(value, escape_char=LIKE_ESCAPE_CHAR)` (`LIKE_ESCAPE_CHAR = "/"`) and emits `ESCAPE '/'` so wildcard characters in user input match literally (note: Spanner does not support SQL `ESCAPE`, so `escape_wildcards` must remain `False` on Spanner)
- The value is wrapped in `%value%` wildcards automatically

### NotInSearchFilter

Inverse of `SearchFilter` — excludes rows matching the pattern (`NOT LIKE` / `NOT ILIKE`, combining multiple `field_name` entries with `AND`). Accepts `ignore_case` and `escape_wildcards`.

```python
from advanced_alchemy.filters import NotInSearchFilter

results = await service.get_many(
    NotInSearchFilter(field_name="email", value="@test.com", ignore_case=True),
)
```

### BeforeAfterFilter

Filter a datetime column by a range (before and/or after a given timestamp; `BeforeAfter` is deprecated in 1.13).

```python
from datetime import datetime, timezone
from advanced_alchemy.filters import BeforeAfterFilter

results = await service.get_many(
    BeforeAfterFilter(
        field_name="created_at",
        before=datetime(2025, 12, 31, tzinfo=timezone.utc),
        after=datetime(2025, 1, 1, tzinfo=timezone.utc),
    ),
)

results = await service.get_many(
    BeforeAfterFilter(field_name="expires_at", before=datetime.now(timezone.utc), after=None),
)
```

- Uses strict inequality: `after < column < before`

### OnBeforeAfterFilter

Like `BeforeAfterFilter` but uses inclusive inequality (`>=` and `<=`; `OnBeforeAfter` is deprecated in 1.13).

```python
from datetime import datetime, timezone
from advanced_alchemy.filters import OnBeforeAfterFilter

results = await service.get_many(
    OnBeforeAfterFilter(
        field_name="scheduled_at",
        on_or_before=datetime(2025, 12, 31, tzinfo=timezone.utc),
        on_or_after=datetime(2025, 1, 1, tzinfo=timezone.utc),
    ),
)
```

### Filtering on Audit Columns

To filter on the `created_at` and `updated_at` audit columns provided by `*AuditBase` classes, use `BeforeAfterFilter` (or `OnBeforeAfterFilter`) with the appropriate `field_name`.

```python
from datetime import datetime, timezone
from advanced_alchemy.filters import BeforeAfterFilter

results = await service.get_many(
    BeforeAfterFilter(field_name="created_at", before=None, after=datetime(2025, 6, 1, tzinfo=timezone.utc)),
)

results = await service.get_many(
    BeforeAfterFilter(field_name="updated_at", before=datetime(2025, 1, 1, tzinfo=timezone.utc), after=None),
)
```

### OrderByFilter

Sort results by a column, model attribute, or SQL expression (`OrderBy` is deprecated in 1.13).

```python
from advanced_alchemy.filters import OrderByFilter

results = await service.get_many(
    OrderByFilter(field_name="created_at", sort_order="desc", nulls="last"),
)
```

- `sort_order`: `"asc"` (default) or `"desc"`
- `nulls`: `"first"`, `"last"`, or `None` (default, database-specific). Compiles to native `NULLS FIRST` / `NULLS LAST` on PostgreSQL, SQLite, Oracle, DuckDB, CockroachDB, and Spanner, and emulates non-native placements on MySQL, MariaDB, and SQL Server (MSSQL) with a leading `CASE WHEN ... IS NULL` sort key.

### LimitOffsetFilter

Pagination via limit and offset (`LimitOffset` is deprecated in 1.13).

```python
from advanced_alchemy.filters import LimitOffsetFilter

results, total = await service.get_many_and_count(
    LimitOffsetFilter(limit=20, offset=0),
)

results, total = await service.get_many_and_count(
    LimitOffsetFilter(limit=20, offset=20),
)
```

### NullFilter / NotNullFilter

`IS NULL` / `IS NOT NULL` on a column (added 1.9).

```python
from advanced_alchemy.filters import NotNullFilter, NullFilter

results = await service.get_many(NullFilter(field_name="deleted_at"))
results = await service.get_many(NotNullFilter(field_name="verified_at"))
```

### ComparisonFilter

A single `field op value` comparison supporting 16 operators (`VALID_OPERATORS`):

- Equality & ordering: `eq`, `ne`, `gt`, `ge`, `lt`, `le`
- Set & range membership: `in`, `notin`, `between` (expects a 2-tuple/list `(low, high)`)
- Pattern matching: `like`, `ilike`, `startswith`, `istartswith`, `endswith`, `iendswith`
- Date equality: `dateeq`

```python
from advanced_alchemy.filters import ComparisonFilter

results = await service.get_many(
    ComparisonFilter(field_name="age", operator="ge", value=18),
    ComparisonFilter(field_name="score", operator="between", value=(50, 100)),
)
```

### ChoicesFilter / BooleanFilter

Added 1.11. `ChoicesFilter` matches a field against an allowed set (an `IN` over a fixed choice list); `BooleanFilter` matches a boolean field (no-op when `value` is `None`, which is handy for optional query params).

```python
from advanced_alchemy.filters import BooleanFilter, ChoicesFilter

results = await service.get_many(ChoicesFilter(field_name="status", values=["active", "pending"]))
results = await service.get_many(BooleanFilter(field_name="is_published", value=True))
```

### ExistsFilter / NotExistsFilter

Correlated `EXISTS` / `NOT EXISTS` built from a list of column expressions combined with `operator` (`"and"` / `"or"`). Both `ExistsFilter.get_exists_clause()` and `NotExistsFilter.get_exists_clause()` propagate invalid model or subquery construction errors rather than silently returning `false()`.

```python
from advanced_alchemy.filters import ExistsFilter

results = await service.get_many(
    ExistsFilter(values=[Post.author_id == User.id], operator="and"),
)
```

### FilterGroup / MultiFilter (composite)

`FilterGroup` joins several filters under one logical operator; `MultiFilter` builds a nested filter tree from a serialized dict (useful for client-driven advanced search).

```python
from advanced_alchemy.filters import BooleanFilter, ComparisonFilter, FilterGroup
from sqlalchemy import or_

group = FilterGroup(
    logical_operator=or_,
    filters=[BooleanFilter("is_featured", True), ComparisonFilter("views", "ge", 1000)],
)
results = await service.get_many(group)
```

> Filter values may also be SQLAlchemy func expressions (1.8+), e.g. comparing against `func.lower(...)`.

### RelationshipFilter & FilterSet[Model] (1.13+)

`RelationshipFilter` compiles correlated `EXISTS` / `NOT EXISTS` subqueries across one-to-many, many-to-one, many-to-many, self-referential, joined-table inheritance, and multi-hop relationships while honoring `SoftDeleteMixin` loader criteria (`MultiFilter` also accepts `"relationship"` nodes with `allowed_relationships`, `max_relationship_depth`, `allowed_fields`, `max_depth`, and `strict` validation guards).

```python
from advanced_alchemy.filters import ComparisonFilter, FilterSet, RelationshipFilter

results = await service.get_many(
    RelationshipFilter(
        relationship="orders",
        filters=[ComparisonFilter(field_name="total", operator="ge", value=100)],
    ),
)


class UserFilterSet(FilterSet[User]):
    filter_fields = ("email", "orders.total")
    sort_fields = ("created_at", "id")
    pagination_type = "cursor"
    pagination_max_size = 100
```

`FilterSet[Model]` exposes typed double-underscore query params (`orders__total__ge=100`) and infers relationship loading automatically while preserving explicit `load=` options.

---

## Composing Filters

Filters are passed as positional arguments and are combined with AND logic:

```python
from datetime import datetime, timezone
from advanced_alchemy.filters import (
    BeforeAfterFilter,
    InCollectionFilter,
    LimitOffsetFilter,
    OrderByFilter,
    SearchFilter,
)

results, total = await service.get_many_and_count(
    SearchFilter(field_name="name", value="acme", ignore_case=True),
    InCollectionFilter(field_name="status", values=["active", "trial"]),
    BeforeAfterFilter(
        field_name="created_at",
        before=datetime(2025, 12, 31, tzinfo=timezone.utc),
        after=datetime(2025, 1, 1, tzinfo=timezone.utc),
    ),
    OrderByFilter(field_name="name", sort_order="asc"),
    LimitOffsetFilter(limit=25, offset=0),
)
```

---

## Pagination Types

### OffsetPagination

Standard offset-based pagination response object for API endpoints.

```python
from advanced_alchemy.filters import LimitOffsetFilter
from advanced_alchemy.service import OffsetPagination


@get("/users")
async def list_users(
    user_service: UserService,
    limit: int = 20,
    offset: int = 0,
) -> OffsetPagination[UserSchema]:
    filters = [LimitOffsetFilter(limit=limit, offset=offset)]
    results, total = await user_service.get_many_and_count(*filters)
    return user_service.to_schema(
        results,
        total,
        filters=filters,
        schema_type=UserSchema,
    )
```

`OffsetPagination` fields:

- `items`: list of results
- `total`: total count of matching records
- `limit`: page size
- `offset`: current offset

### CursorFilter & CursorPagination (1.13+)

`CursorFilter` implements first-party keyset pagination (`CursorPagination[T]` with `next_cursor`, `previous_cursor`, `has_next`, `has_previous`) using ordered keys plus a primary-key tiebreaker, optional HMAC signing (`secret`), expiration (`ttl`), and AES-256-GCM encryption (`encrypted=True` via `advanced-alchemy[cryptography]`):

```python
from advanced_alchemy.filters import CursorFilter, CursorKey
from advanced_alchemy.service import CursorPagination

cursor_filter = CursorFilter(
    keys=[CursorKey("created_at", sort_order="desc"), "id"],
    limit=25,
    cursor=request_cursor,
    secret=cursor_secret,
    encrypted=True,
)
results, total = await service.get_many_and_count(cursor_filter)
page: CursorPagination[UserSchema] = service.to_schema(
    results,
    total,
    filters=[cursor_filter],
    schema_type=UserSchema,
)
```

In `FilterConfig` and `FilterSet`, set `pagination_type="cursor"`, `pagination_max_size`, and `pagination_cursor_secret` (or `ADVANCED_ALCHEMY_PAGINATION_CURSOR_SECRET` / `SECRET_KEY`); framework cursor providers reject unsigned tokens.

---

## Litestar Filter Dependencies

### create_filter_dependencies()

Automatically creates Litestar dependency providers that parse filter parameters from query strings using `FilterConfig`:

```python
from uuid import UUID

from advanced_alchemy.extensions.litestar.providers import (
    ChoiceField,
    FieldNameType,
    create_filter_dependencies,
)

filter_deps = create_filter_dependencies(
    {
        "id_filter": UUID,
        "id_field": "id",
        "search": {"name", "email"},
        "search_ignore_case": True,
        "created_at": True,
        "updated_at": True,
        "pagination_type": "limit_offset",
        "pagination_size": 20,
        "sort_field": "created_at",
        "sort_order": "desc",
        "in_fields": {FieldNameType(name="team_id", type_hint=UUID)},
        "not_in_fields": {"role"},
        "boolean_fields": {"is_active", "is_verified"},
        "choice_fields": [ChoiceField(name="status", choices=("active", "pending", "suspended"))],
    }
)
```

| `FilterConfig` Key | Type | Generated Query Parameter(s) |
| --- | --- | --- |
| `id_filter` | `type[UUID \| int \| str]` | `ids` |
| `id_field` | `str` (default `"id"`) | Target model column for `id_filter` |
| `search` | `str \| set[str] \| list[str]` | `searchString` |
| `search_ignore_case` | `bool` | `searchIgnoreCase` |
| `search_escape_wildcards` | `bool` | Escapes `%` and `_` in `SearchFilter` (no extra query param) |
| `created_at` | `bool` | `createdBefore`, `createdAfter` |
| `updated_at` | `bool` | `updatedBefore`, `updatedAfter` |
| `pagination_type` | `Literal["limit_offset", "cursor"]` | `currentPage` / `pageSize` or `cursor` / `pageSize` |
| `pagination_size` | `int` (default `20`) | Default `pageSize` value |
| `pagination_max_size` | `int \| None` | Optional upper bound on `pageSize` (enforced in OpenAPI and validation) |
| `pagination_cursor_secret` | `str \| bytes \| None` | Signing/encryption secret for `cursor` pagination (required by providers; falls back to `ADVANCED_ALCHEMY_PAGINATION_CURSOR_SECRET` / `SECRET_KEY`) |
| `pagination_cursor_ttl` | `int \| float \| timedelta \| None` | Optional cursor token expiration |
| `pagination_cursor_encrypted` | `bool` | Encrypt cursor tokens with AES-256-GCM (`advanced-alchemy[cryptography]`) |
| `filter_fields` / `sort_fields` | `FilterFieldsSpec` / `Collection[str]` | Declarative dotted-path filter fields and repeatable `orderBy` allowlist |
| `sort_field` | `str \| set[str] \| list[str]` | `orderBy` |
| `sort_order` | `Literal["asc", "desc"]` | `sortOrder` |
| `sort_nulls` | `Literal["first", "last"] \| None` | Pins `OrderByFilter(nulls=...)` placement |
| `in_fields` | `FieldNameConfig` | `<field>In` (camelCase by default, e.g. `teamIdIn`) |
| `not_in_fields` | `FieldNameConfig` | `<field>NotIn` (camelCase by default, e.g. `roleNotIn`) |
| `boolean_fields` | `FieldNameConfig` | `<field>` boolean query param (camelCase by default, e.g. `isActive`) |
| `choice_fields` | `ChoiceFieldConfig` | `<field>` literal choice query param (`ChoiceField(name, choices)` or `(name, choices)`) |
| `alias_generator` | `Literal["snake_case", "camel_case"] \| Callable[[str], str]` | Maps snake_case parameter names (`created_before`, `page_size`, `sort_order`, or field names) to public query parameters in Litestar and FastAPI (defaults to camelCase; pass `"snake_case"` to keep snake_case) |

### Using in Litestar Routes

```python
from advanced_alchemy.filters import FilterTypes
from litestar import get
from litestar.di import Provide


@get("/users", dependencies=filter_deps)
async def list_users(
    user_service: UserService,
    filters: list[FilterTypes],
) -> OffsetPagination[UserSchema]:
    results, total = await user_service.get_many_and_count(*filters)
    return user_service.to_schema(
        results,
        total,
        filters=filters,
        schema_type=UserSchema,
    )
```

### Controller-Level Filter Configuration

Apply filter dependencies at the controller level for all routes:

```python
from litestar import Controller, get
from advanced_alchemy.extensions.litestar.providers import create_filter_dependencies


class UserController(Controller):
    path = "/users"
    dependencies = create_filter_dependencies(
        {
            "search": {"name", "email"},
            "pagination_type": "limit_offset",
            "sort_field": "created_at",
        }
    )

    @get()
    async def list_users(
        self,
        user_service: UserService,
        filters: list[FilterTypes],
    ) -> OffsetPagination[UserSchema]:
        results, total = await user_service.get_many_and_count(*filters)
        return user_service.to_schema(
            results,
            total,
            filters=filters,
            schema_type=UserSchema,
        )
```

---

## Custom Filter Creation

Create domain-specific filters by building on existing filter types:

```python
from advanced_alchemy.filters import FilterTypes, InCollectionFilter, BeforeAfterFilter


def active_users_filter() -> list[FilterTypes]:
    """Pre-built filter for active users."""
    return [
        InCollectionFilter(field_name="is_active", values=[True]),
    ]


def recent_items_filter(days: int = 30) -> list[FilterTypes]:
    """Filter for items created in the last N days."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    return [
        BeforeAfterFilter(field_name="created_at", before=None, after=cutoff),
    ]


class UserService(SQLAlchemyAsyncRepositoryService[m.User]):
    """User service using custom composite filters."""

    async def list_active(self, *extra_filters: FilterTypes) -> list[m.User]:
        """List active users with optional additional filters."""
        filters = [*active_users_filter(), *extra_filters]
        return await self.get_many(*filters)
```

---

## Frontend Integration Patterns

### Mapping Frontend Table Parameters to Filters

Common pattern for mapping frontend data-table query parameters to AA filters:

```python
from advanced_alchemy.filters import (
    FilterTypes,
    LimitOffsetFilter,
    OrderByFilter,
    SearchFilter,
)


def build_filters(
    *,
    page: int = 1,
    page_size: int = 20,
    sort_field: str | None = None,
    sort_order: str = "asc",
    search: str | None = None,
    search_field: str = "name",
) -> list[FilterTypes]:
    """Convert frontend table params to AA filters."""
    filters: list[FilterTypes] = [
        LimitOffsetFilter(limit=page_size, offset=(page - 1) * page_size),
    ]
    if sort_field:
        filters.append(OrderByFilter(field_name=sort_field, sort_order=sort_order))
    if search:
        filters.append(
            SearchFilter(field_name=search_field, value=search, ignore_case=True),
        )
    return filters
```

### Pagination Response Mapping

OffsetPagination maps directly to frontend table expectations:

```json
{
  "items": [],
  "total": 150,
  "limit": 20,
  "offset": 0
}
```

Frontend calculates:

- `total_pages = ceil(total / limit)`
- `current_page = (offset / limit) + 1`
