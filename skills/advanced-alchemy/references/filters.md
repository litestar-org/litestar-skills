# Filter and Pagination System

- [Built-in Filters](#built-in-filters)
- [Operators, Wildcards, and Null Ordering](#operators-wildcards-and-null-ordering)
- [Composite Filters, `RelationshipFilter`, and `FilterSet` (`1.13+`)](#composite-filters-relationshipfilter-and-filterset-113)
- [Pagination (`OffsetPagination` and `CursorFilter`)](#pagination-offsetpagination-and-cursorfilter)
- [`FilterConfig` Reference and Framework Wiring](#filterconfig-reference-and-framework-wiring)

Pass filters positionally to `get_many()` / `get_many_and_count()`; they combine with `AND`. Annotate filter lists with `FilterTypes`. Never use deprecated short aliases (`BeforeAfter`, `OnBeforeAfter`, `CollectionFilter`, `LimitOffset`, `OrderBy`).

## Built-in Filters

| Filter | Key Parameters | SQL Behavior |
| --- | --- | --- |
| `InCollectionFilter` | `field_name`, `values` | `IN` (use `field_name="id"` for PK lists) or `= ANY(:values)` |
| `NotInCollectionFilter` | `field_name`, `values` | `NOT IN` or `!= ALL(:values)` (`1.13+` excludes every value) |
| `SearchFilter` | `field_name` (`str \| set[str]`), `value`, `ignore_case=False`, `escape_wildcards=False` | `%value%` `LIKE`/`ILIKE`, `OR` across multiple fields |
| `NotInSearchFilter` | Same as `SearchFilter` | `NOT LIKE`/`NOT ILIKE`, `AND` across multiple fields |
| `BeforeAfterFilter` | `field_name`, `before`, `after` | Strict range: `after < col < before` |
| `OnBeforeAfterFilter` | `field_name`, `on_or_before`, `on_or_after` | Inclusive range: `>=` and `<=` |
| `OrderByFilter` | `field_name`, `sort_order="asc"`, `nulls=None` | Sort by column, attribute, or expression |
| `LimitOffsetFilter` | `limit`, `offset` | Offset pagination |
| `NullFilter` / `NotNullFilter` | `field_name` | `IS NULL` / `IS NOT NULL` |
| `ComparisonFilter` | `field_name`, `operator`, `value` | Single comparison using one of 16 `VALID_OPERATORS` |
| `ChoicesFilter` | `field_name`, `values` | `IN` over a fixed allowed value set |
| `BooleanFilter` | `field_name`, `value` | Boolean match; no-op when `value is None` |
| `ExistsFilter` / `NotExistsFilter` | `values`, `operator="and"` | Correlated `EXISTS` / `NOT EXISTS` |

```python
from datetime import datetime, timezone
from advanced_alchemy.filters import (
    BeforeAfterFilter,
    BooleanFilter,
    ComparisonFilter,
    ExistsFilter,
    InCollectionFilter,
    LimitOffsetFilter,
    OrderByFilter,
    SearchFilter,
)

results, total = await service.get_many_and_count(
    SearchFilter(field_name={"name", "email"}, value="100%_acme", ignore_case=True, escape_wildcards=True),
    InCollectionFilter(field_name="status", values=["active", "trial"]),
    BooleanFilter(field_name="is_verified", value=True),
    ComparisonFilter(field_name="score", operator="between", value=(50, 100)),
    BeforeAfterFilter(field_name="created_at", after=datetime(2025, 1, 1, tzinfo=timezone.utc), before=None),
    OrderByFilter(field_name="created_at", sort_order="desc", nulls="last"),
    LimitOffsetFilter(limit=25, offset=0),
)
```

## Operators, Wildcards, and Null Ordering

- **`VALID_OPERATORS`** (16): `eq`, `ne`, `gt`, `ge`, `lt`, `le`, `in`, `notin`, `between` (2-tuple/list), `like`, `ilike`, `startswith`, `istartswith`, `endswith`, `iendswith`, `dateeq`.
- **`dateeq` (`1.13+`)**: Uses UTC-normalized SARGABLE date-range predicates with cross-dialect fallback.
- **Wildcard escaping**: Setting `escape_wildcards=True` calls `escape_like_value(value, escape_char=LIKE_ESCAPE_CHAR)` (`LIKE_ESCAPE_CHAR = "/"`), escaping `%`, `_`, and `/` and emitting `ESCAPE '/'`. Leave `escape_wildcards=False` on Spanner (no SQL `ESCAPE` support).
- **`OrderByFilter.nulls`**: `"first"`, `"last"`, or `None`. Native `NULLS FIRST`/`LAST` on PostgreSQL, SQLite, Oracle, DuckDB, CockroachDB, and Spanner; emulated via `CASE WHEN ... IS NULL` on MySQL, MariaDB, and MSSQL.
- **`ExistsFilter` / `NotExistsFilter` (`1.13+`)**: Propagate invalid model/subquery construction errors rather than returning `false()`, and handle aliased, joined-table-inheritance, and Core `FromClause` targets.

## Composite Filters, `RelationshipFilter`, and `FilterSet` (`1.13+`)

Use `FilterGroup` to combine filters under a SQLAlchemy logical operator (`or_`, `and_`), or `MultiFilter` for nested client-driven filter dicts. Filter values may also be SQLAlchemy `func` expressions.

`RelationshipFilter` and `FilterSet[Model]` are `1.13+` prerelease features (`RelationshipFilter` compiles correlated `EXISTS` / `NOT EXISTS` across 1-N, N-1, M-N, self-referential, JTI, and multi-hop relationships while honoring `SoftDeleteMixin`; `MultiFilter` also accepts `"relationship"` nodes with `allowed_relationships`, `max_relationship_depth`, `allowed_fields`, `max_depth`, and `strict`):

```python
# pragma: prerelease-example
from advanced_alchemy.filters import (
    BooleanFilter,
    ComparisonFilter,
    FilterGroup,
    FilterSet,
    RelationshipFilter,
)
from sqlalchemy import or_

group = FilterGroup(
    logical_operator=or_,
    filters=[BooleanFilter("is_featured", True), ComparisonFilter("views", "ge", 1000)],
)
rel_filter = RelationshipFilter(
    relationship="orders",
    filters=[ComparisonFilter(field_name="total", operator="ge", value=100)],
)
results = await service.get_many(group, rel_filter)


class UserFilterSet(FilterSet[User]):
    filter_fields = ("email", "orders.total")
    sort_fields = ("created_at", "id")
    pagination_type = "cursor"
    pagination_max_size = 100
```

`FilterSet[Model]` exposes typed double-underscore query params (e.g. `orders__total__ge=100`) and infers relationship loading automatically while preserving explicit `load=`.

## Pagination (`OffsetPagination` and `CursorFilter`)

- **`OffsetPagination[T]`**: Fields `items`, `total`, `limit`, `offset`. Built with `service.to_schema(results, total, filters=filters, schema_type=Schema)`.
- **`CursorFilter` / `CursorPagination[T]` (`1.13+` prerelease)**: Keyset pagination with `next_cursor`, `previous_cursor`, `has_next`, `has_previous`, ordered keys plus PK tiebreaker, HMAC signing (`secret`), expiration (`ttl`), and AES-256-GCM encryption (`encrypted=True`, requires `advanced-alchemy[cryptography]`). Framework cursor providers reject unsigned tokens.

```python
# pragma: prerelease-example
from advanced_alchemy.filters import CursorFilter, CursorKey
from advanced_alchemy.service import CursorPagination

cursor_filter = CursorFilter(
    keys=[CursorKey("created_at", sort_order="desc"), "id"],
    limit=25,
    cursor=request_cursor,
    secret=cursor_secret,
    encrypted=True,
)
rows, total = await service.get_many_and_count(cursor_filter)
page: CursorPagination[UserSchema] = service.to_schema(rows, total, filters=[cursor_filter], schema_type=UserSchema)
```

## `FilterConfig` Reference and Framework Wiring

Used by Litestar `create_filter_dependencies(config)` and FastAPI `alchemy.provide_filters(config)`:

| Key | Query Param(s) / Effect |
| --- | --- |
| `id_filter` / `id_field` | `ids` (`InCollectionFilter` targeting `id_field`, default `"id"`) |
| `search` / `search_ignore_case` / `search_escape_wildcards` | `searchString`, `searchIgnoreCase`, wildcard escaping toggle |
| `created_at` / `updated_at` | `createdBefore`/`createdAfter`, `updatedBefore`/`updatedAfter` |
| `pagination_type` | `"limit_offset"` (`currentPage`/`pageSize`) or `"cursor"` (`cursor`/`pageSize`) |
| `pagination_size` / `pagination_max_size` | Default `pageSize` (`20`) and OpenAPI/validation cap |
| `pagination_cursor_secret` | Secret for cursor tokens (fallback: `ADVANCED_ALCHEMY_PAGINATION_CURSOR_SECRET` / `SECRET_KEY`) |
| `pagination_cursor_ttl` / `pagination_cursor_encrypted` | Cursor expiry (`int \| float \| timedelta`) and AES-256-GCM toggle |
| `filter_fields` / `sort_fields` | Dotted-path `FilterSet` fields and repeatable `orderBy` allowlist |
| `sort_field` / `sort_order` / `sort_nulls` | `orderBy`, `sortOrder`, pinned `OrderByFilter(nulls=...)` |
| `in_fields` / `not_in_fields` | `<field>In` / `<field>NotIn` (use `FieldNameType(name=..., type_hint=...)`) |
| `boolean_fields` | `<field>` optional bool param |
| `choice_fields` | `<field>` literal choice param (`ChoiceField(name, choices)`) |
| `alias_generator` | `"camel_case"` (default), `"snake_case"`, or callable |

In Litestar, pass `dependencies=create_filter_dependencies({...})` and annotate the handler param as `filters: NamedDependency[SkipValidation[list[FilterTypes]]]`. For custom domain filters, return `list[FilterTypes]` from helper functions and unpack them alongside request filters into `service.get_many(*filters)`.
