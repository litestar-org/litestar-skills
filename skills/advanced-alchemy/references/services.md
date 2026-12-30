# Service Layer Patterns

- [Service Types](#service-types)
- [Lifecycle Hooks and Schema Dumping](#lifecycle-hooks-and-schema-dumping)
- [CRUD, Filtering, and Pagination](#crud-filtering-and-pagination)
- [Eager Loading and Row Locking](#eager-loading-and-row-locking)
- [Shared-Session Composition (`ServiceGroup`)](#shared-session-composition-servicegroup)
- [Slugs and Relationships in Hooks](#slugs-and-relationships-in-hooks)
- [Read-Only Analytics (`QueryService`)](#read-only-analytics-queryservice)
- [Fixtures and Sharded JSONL Export](#fixtures-and-sharded-jsonl-export)

## Service Types

Sync counterparts replace `Async` with `Sync` (`SQLAlchemySyncRepositoryService`, `SQLAlchemySyncRepositoryReadService`, `SQLAlchemySyncQueryService`).

| Service | Purpose |
| --- | --- |
| `SQLAlchemyAsyncRepositoryService` | Full CRUD + lifecycle hooks |
| `SQLAlchemyAsyncRepositoryReadService` | Read-only (`get_many`, `get`, `get_or_none`, `count`, `exists`) |
| `SQLAlchemyAsyncQueryService` | Read-only arbitrary SQL queries |
| `ServiceGroup` (`1.13+`) | Coordinates multiple services on one shared session |

```python
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from advanced_alchemy.service import ModelDictT, SchemaDumpConfig, SQLAlchemyAsyncRepositoryService


class UserService(SQLAlchemyAsyncRepositoryService[User]):
    class Repo(SQLAlchemyAsyncRepository[User]):
        model_type = User

    repository_type = Repo
    match_fields = ["email"]
    schema_dump_config = SchemaDumpConfig(exclude_unset=True, exclude_none=True)

    async def to_model_on_create(self, data: ModelDictT[User]) -> ModelDictT[User]:
        if isinstance(data, dict) and "email" in data:
            data["email"] = data["email"].strip().lower()
        return data
```

## Lifecycle Hooks and Schema Dumping

Extension points: `to_model_on_create`, `to_model_on_update`, `to_model_on_upsert`, `to_model_on_delete`.

- Use `schema_dump(data, config=...)`, `is_dict`, `is_dict_with_field`, and `is_dict_without_field` from `advanced_alchemy.service` to normalize input dicts, DTO data, Pydantic models, msgspec structs, attrs classes, or dataclasses.
- Set `schema_dump_config` on the service class for defaults, or pass `schema_dump_config=` per call to `create`, `create_many`, `update`, `update_many`, `upsert`, `upsert_many`, `get_or_upsert`, or `get_and_update`.
- `ResultConverter.to_schema()` (`1.13+`) accepts stdlib and Pydantic dataclasses, single SQLAlchemy `Row` values (not treated as sequences), nested `TypedDict` ORM relationships (direct, sequence, mapping), and parameterized `Struct` / `TypedDict` targets (including `Optional` / `Annotated`).

## CRUD, Filtering, and Pagination

Use `get_many()` / `get_many_and_count()` (not deprecated `list()` / `list_and_count()`).

```python
from advanced_alchemy.filters import LimitOffsetFilter, OrderByFilter, SearchFilter
from advanced_alchemy.service import OffsetPagination

user = await service.create({"email": "test@example.com", "name": "Test"})
user = await service.get(user_id)
user = await service.get_or_none(user_id)
user = await service.get_one_or_none(email="test@example.com")
user = await service.update({"name": "New Name"}, item_id=user_id)
user = await service.upsert({"email": "test@example.com", "name": "Test"})
users = await service.upsert_many(
    [{"email": "a@example.com"}, {"email": "b@example.com"}],
    match_fields=["email"],
    no_merge=False,
    chunk_size=None,
)
await service.delete(user_id)
await service.delete_many([user_id])

filters = [
    LimitOffsetFilter(limit=20, offset=0),
    OrderByFilter(field_name="created_at", sort_order="desc"),
    SearchFilter(field_name="name", value="john", ignore_case=True),
]
rows, total = await service.get_many_and_count(*filters)
page: OffsetPagination[UserSchema] = service.to_schema(rows, total, filters=filters, schema_type=UserSchema)
```

With `count_with_window_function=True` (default in 1.x) and `LimitOffsetFilter`, an empty page past the last row runs a fallback `COUNT` so `total` stays accurate instead of collapsing to `0`.

## Eager Loading and Row Locking

- Pass `load=[selectinload(User.roles), undefer_group("security_sensitive")]` to override default loaders per query.
- For pessimistic locking (`SELECT ... FOR UPDATE`), pass `with_for_update=True` (or a `ForUpdateArg` dict) to `get_one()`, `get_one_or_none()`, `update()`, `upsert()`, `get_or_upsert()`, `get_and_update()`, or `self.repository.get()`. `service.get()` does **not** accept `with_for_update`.
- Catch `NotFoundError` for missing rows and `IntegrityError` / `DuplicateKeyError` / `ForeignKeyError` for constraint violations; non-integrity `StatementError` subclasses raise `RepositoryError` in `1.13+`.

## Shared-Session Composition (`ServiceGroup`)

In `1.13+` prerelease, declare a `ServiceGroup` subclass so multiple services share one session with LIFO teardown:

```python
# pragma: prerelease-example
from advanced_alchemy.service import ServiceGroup
from sqlalchemy.ext.asyncio import AsyncSession


class AuthServices(ServiceGroup):
    session: AsyncSession
    roles: RoleService
    users: UserService


async with AuthServices.new(config=alchemy_config) as services:
    role = await services.roles.create({"name": "admin"})
    await services.users.create({"email": "ada@example.com", "role_id": role.id})
    await services.session.commit()
```

Pass `AuthServices(session)` to bind an existing session. Register with DI via `create_service_provider(AuthServices, config=...)` (Litestar) or `alchemy.provide_service(AuthServices)` (FastAPI). For single-service helpers without `ServiceGroup`, instantiate child services lazily with `session=self.repository.session`.

## Slugs and Relationships in Hooks

Combine `SQLAlchemyAsyncSlugRepository` and `UniqueMixin` inside `to_model_on_create` / `to_model_on_update` / `to_model_on_upsert`:

```python
from advanced_alchemy.repository import SQLAlchemyAsyncSlugRepository
from advanced_alchemy.service import (
    ModelDictT,
    SQLAlchemyAsyncRepositoryService,
    is_dict,
    is_dict_without_field,
    schema_dump,
)
from advanced_alchemy.utils.text import slugify


class ProjectService(SQLAlchemyAsyncRepositoryService[Project]):
    class Repo(SQLAlchemyAsyncSlugRepository[Project]):
        model_type = Project

    repository_type = Repo
    match_fields = ["name"]

    async def to_model_on_create(self, data: ModelDictT[Project]) -> Project:
        data = schema_dump(data)
        if is_dict(data):
            if is_dict_without_field(data, "slug"):
                data["slug"] = await self.repository.get_available_slug(data["name"])
            tag_names: list[str] = data.pop("tags", [])
            obj = await super().to_model(data, "create")
            obj.tags.extend(
                [await Tag.as_unique_async(self.repository.session, name=t, slug=slugify(t)) for t in tag_names]
            )
            return obj
        return await super().to_model(data, "create")
```

## Read-Only Analytics (`QueryService`)

Wrap raw SQL in `wrap_sqlalchemy_exception()` and convert rows via `service.to_schema()`:

```python
from advanced_alchemy.exceptions import wrap_sqlalchemy_exception
from advanced_alchemy.service import OffsetPagination, SQLAlchemyAsyncQueryService
from sqlalchemy import RowMapping, text


class StatsService(SQLAlchemyAsyncQueryService):
    async def users_by_week(self) -> list[RowMapping]:
        stmt = text(
            "SELECT date_trunc('week', joined_at) AS week, count(id) AS new_users "
            "FROM user_account GROUP BY 1 ORDER BY 1"
        )
        with wrap_sqlalchemy_exception():
            result = await self.repository.session.execute(stmt)
            return list(result.mappings())


# page: OffsetPagination[UsersByWeek] = stats_service.to_schema(data=rows, schema_type=UsersByWeek)
```

## Fixtures and Sharded JSONL Export

`advanced_alchemy.utils.fixtures` ships `open_fixture_async` / `open_fixture_sync`, `iter_fixture_async` / `iter_fixture_sync`, and `write_fixture_async` / `write_fixture_sync` (supporting `.json`, `.jsonl`, `.csv`, `compression=`, `max_bytes=`, `max_records=`). Nested ZIP archives prefer matching filenames while ignoring `__MACOSX/` and `._*` entries (`1.13+`).

```python
from pathlib import Path
from advanced_alchemy.utils.fixtures import iter_fixture_async, open_fixture_async, write_fixture_async


async def seed_and_export(fixtures_path: Path, roles: list[dict[str, str]]) -> list[Path]:
    async with RoleService.new(config=alchemy_config) as role_service:
        rows = await open_fixture_async(fixtures_path, "role")
        await role_service.upsert_many(match_fields=["name"], data=rows, auto_commit=True)

    shards = await write_fixture_async(
        fixtures_path,
        "role",
        roles,
        file_format="jsonl",
        compression="gzip",
        max_bytes=1_000_000,
        max_records=5_000,
    )
    async for batch in iter_fixture_async(fixtures_path, "role", batch_size=500):
        _ = len(batch)
    return shards
```
