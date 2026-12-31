# Service Layer and Repositories

Contents:

- [Stack Selection](#stack-selection)
- [Branch A: `advanced-alchemy` Repository Service](#branch-a-advanced-alchemy-repository-service)
- [Branch B: `sqlspec` Async Service](#branch-b-sqlspec-async-service)
- [Branch C: Raw SQLAlchemy](#branch-c-raw-sqlalchemy)

## Stack Selection

Stay consistent with the project's persistence layer — never mix `advanced-alchemy` repository calls and `sqlspec` driver calls in one Controller.

| Stack | Base Class | Best For |
| --- | --- | --- |
| `advanced-alchemy` | `SQLAlchemyAsyncRepositoryService` | ORM CRUD, audit fields, soft-delete, relationship loading, Alembic. |
| `sqlspec` | `SQLSpecAsyncService` / `SQLSpecSyncService` | Explicit SQL / `sql` builder, multi-adapter drivers, cursor pagination, Arrow. |
| Raw SQLAlchemy | Thin service over `async_sessionmaker` | Existing SQLAlchemy Core/ORM apps without `advanced-alchemy`. |

## Branch A: `advanced-alchemy` Repository Service

`list()` and `list_and_count()` are deprecated since `advanced-alchemy` 1.10 (removed in 2.0) — always use `get_many()` and `get_many_and_count()`.

```python
from __future__ import annotations

from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from advanced_alchemy.service import ModelDictT, SQLAlchemyAsyncRepositoryService, is_dict


class UserRepository(SQLAlchemyAsyncRepository[UserModel]):
    model_type = UserModel


class UserService(SQLAlchemyAsyncRepositoryService[UserModel]):
    repository_type = UserRepository

    async def to_model_on_create(self, data: ModelDictT[UserModel]) -> ModelDictT[UserModel]:
        data = await super().to_model_on_create(data)
        if is_dict(data) and "email" in data:
            data["email"] = str(data["email"]).lower().strip()
        return data
```

Built-in methods:

- Reads: `get(id)` (raises `NotFoundError`), `get_one(*filters, **kw)`, `get_one_or_none(...)`, `get_many(...)`, `get_many_and_count(...)`, `exists(...)`, `count(...)`.
- Writes: `create`, `create_many`, `update`, `update_many`, `upsert`, `upsert_many`, `get_or_upsert`, `get_and_update`, `delete`, `delete_many`, `delete_where(..., sanity_check=True)`.
- Mapping: `to_model(data, operation=None)`, `to_schema(data, total=None, filters=None, *, schema_type=...)` (returns `T` or `OffsetPagination[T]` / `CursorPagination[T]`).
- Lifecycle hooks: `to_model_on_create`, `to_model_on_update`, `to_model_on_delete`, `to_model_on_upsert`. Inspect with `is_dict`, `is_msgspec_struct`, `is_pydantic_model`, `is_dto_data`.
- Outside HTTP DI (CLI, workers, tests): use `async with UserService.new(config=alchemy) as svc:`.
- Custom joins/CTEs/window queries belong inside the service class via `self.repository.session`; never leak `self.repository.session` into Controllers.

## Branch B: `sqlspec` Async Service

`SQLSpecAsyncService` (`sqlspec.service`) takes either `session=driver` (request-scoped) or `config=app_db` (config-held standalone mode), plus optional `loader=SQLFileLoader()`.

- Built-in methods: `paginate`, `paginate_limit_offset`, `paginate_cursor`, `get_one` (raises `NotFoundError`), `exists`, `provide_session`, `begin_transaction` (savepoints when nested), `begin`/`commit`/`rollback`.
- Driver methods on `self.driver`: `select`, `select_one`, `select_one_or_none`, `select_value`, `select_value_or_none`, `select_with_total`, `execute`, `execute_many`.

Prefer the **config-held pattern** when handlers do slow non-DB work (Argon2 hashing, uploads, external HTTP, SSE) so connections are checked out only for the query duration instead of the whole request:

```python
from uuid import UUID

from dishka import Provider, Scope, provide
from sqlspec.adapters.asyncpg import AsyncpgConfig, AsyncpgDriver
from sqlspec.loader import SQLFileLoader
from sqlspec.service import SQLSpecAsyncService


class AsyncpgService(SQLSpecAsyncService[AsyncpgDriver]):
    def __init__(self, app_db: AsyncpgConfig, loader: SQLFileLoader) -> None:
        super().__init__(config=app_db, loader=loader)


class AccountService(AsyncpgService):
    async def get_user(self, user_id: UUID) -> User:
        assert self.loader is not None
        return await self.get_one(
            self.loader.get_sql("accounts-get-user"),
            user_id=user_id,
            schema_type=User,
            error_message=f"User {user_id} not found",
        )

    async def register_user(self, data: UserCreate) -> User:
        assert self.loader is not None
        password_hash = await hash_password(data.password)
        async with self.provide_session() as session:
            return await session.select_one(
                self.loader.get_sql("accounts-insert-user"),
                email=data.email.lower().strip(),
                password_hash=password_hash,
                schema_type=User,
            )


class DatabaseProvider(Provider):
    scope = Scope.REQUEST

    @provide(scope=Scope.APP)
    def provide_loader(self) -> SQLFileLoader:
        return SQLFileLoader()

    account_service = provide(AccountService)
```

In `session=driver` mode, call `async with self.begin_transaction():` around writes on `self.driver`.

## Branch C: Raw SQLAlchemy

Inject `AsyncSession` via `Provide` or Dishka into a thin service class and convert ORM rows explicitly with `msgspec.convert(..., type=PostSchema, from_attributes=True)`.

See [exceptions.md](exceptions.md), [filters-and-pagination.md](filters-and-pagination.md), [dtos.md](dtos.md), and sibling skills `advanced-alchemy` / `sqlspec`.
