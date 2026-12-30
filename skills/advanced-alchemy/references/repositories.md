# Repository Patterns

- [Repository Types](#repository-types)
- [Nested, Slug, and Query Repositories](#nested-slug-and-query-repositories)
- [In-Memory Test Repositories](#in-memory-test-repositories)
- [Core Methods](#core-methods)
- [Bulk Upsert Dispatch and Fallback](#bulk-upsert-dispatch-and-fallback)
- [1.13+ Behavioral Changes](#113-behavioral-changes)

Always use `get_many()` and `get_many_and_count()`; `list()` and `list_and_count()` are deprecated aliases removed in 2.0.

## Repository Types

Sync variants replace `Async` with `Sync` (`SQLAlchemySyncRepository`, `SQLAlchemySyncSlugRepository`, `SQLAlchemySyncQueryRepository`).

| Repository | Purpose |
| --- | --- |
| `SQLAlchemyAsyncRepository` | Standard CRUD (requires `model_type`) |
| `SQLAlchemyAsyncSlugRepository` | CRUD + `get_available_slug()` for `SlugKey` models |
| `SQLAlchemyAsyncQueryRepository` | Read-only SQL / reporting queries (no `model_type`) |

Set `uniquify = True` when loading many-to-many graphs with joined loaders.

## Nested, Slug, and Query Repositories

Define the repository as an inner class on the service unless it is shared directly outside the service:

```python
from advanced_alchemy.repository import (
    SQLAlchemyAsyncQueryRepository,
    SQLAlchemyAsyncRepository,
    SQLAlchemyAsyncSlugRepository,
)
from advanced_alchemy.service import SQLAlchemyAsyncRepositoryService
from sqlalchemy import text


class ArticleService(SQLAlchemyAsyncRepositoryService[Article]):
    class Repo(SQLAlchemyAsyncSlugRepository[Article]):
        model_type = Article

    repository_type = Repo


class ReportRepository(SQLAlchemyAsyncQueryRepository):
    async def activity_summary(self, user_id: str):
        result = await self.session.execute(
            text("SELECT count(*) AS total FROM activity WHERE user_id = :user_id"),
            {"user_id": user_id},
        )
        return result.mappings().first()
```

Direct repository usage outside a service: `repo = UserRepository(session=session)`.

## In-Memory Test Repositories

`advanced_alchemy.repository.memory` provides `SQLAlchemyAsyncMockRepository`, `SQLAlchemyAsyncMockSlugRepository`, `SQLAlchemySyncMockRepository`, and `SQLAlchemySyncMockSlugRepository`. They implement the production repository protocols, wrap a process-wide store keyed by model type, and in `1.13+` use lightweight `MockDialect` / `Select` placeholders instead of `create_autospec`.

- Swap only the repository base class and `repository_type` on your test service subclass.
- Reset state with `SQLAlchemyAsyncMockRepository.__database_clear__()` (or sync equivalent) in an autouse fixture.
- `get_one_or_none()` raises `MultipleResultsFoundError` when more than one row matches (`1.13+`).
- Supported filter subset: `LimitOffsetFilter`, `CursorFilter`, `BeforeAfterFilter`, `OnBeforeAfterFilter`, `InCollectionFilter`, `NotInCollectionFilter`, `SearchFilter`, `NotInSearchFilter`, `OrderByFilter`, `ExistsFilter`, `NotExistsFilter`, `RelationshipFilter`, `MultiFilter`, and `FilterSet` (unsupported SQL expressions raise `RepositoryError`). `load`, `loader_options`, and `execution_options` are ignored.
- Do **not** use mocks to verify dialect SQL, `MergeStatement`, `OnConflictUpsert`, triggers, or Alembic migrations; use `pytest-databases` container fixtures for those tests.

```python
import pytest
from advanced_alchemy.repository.memory import SQLAlchemyAsyncMockRepository


class TaskMockRepo(SQLAlchemyAsyncMockRepository[Task]):
    model_type = Task


@pytest.fixture(autouse=True)
def _clear_mock_store() -> None:
    SQLAlchemyAsyncMockRepository.__database_clear__()
```

## Core Methods

```python
row = await repo.add(instance)
rows = await repo.add_many([inst1, inst2])

row = await repo.get(item_id, with_for_update=False)
row = await repo.get_or_none(item_id)
row = await repo.get_one_or_none(email="x@y.com")
rows = await repo.get_many(*filters)
rows, total = await repo.get_many_and_count(*filters)

row = await repo.update(instance)
rows = await repo.update_many([inst1, inst2])
row = await repo.upsert(instance, match_fields=["email"])
rows = await repo.upsert_many(
    [inst1, inst2],
    match_fields=["email"],
    no_merge=False,
    chunk_size=None,
)

row = await repo.delete(item_id)
exists = await repo.exists(email="x@y.com")
count = await repo.count()
```

Note: `repo.get(...)` accepts `with_for_update`; on services, pass `with_for_update` to `get_one()`, `get_one_or_none()`, `update()`, `upsert()`, `get_or_upsert()`, or `get_and_update()` (not `service.get()`).

## Bulk Upsert Dispatch and Fallback

`upsert_many(..., match_fields=..., no_merge=False, chunk_size=None)` delegates to `resolve_upsert_strategy()` in [operations.md](operations.md) when `match_fields` matches a primary key or non-partial unique constraint/index:

- **PostgreSQL / SQLite / DuckDB / CockroachDB**: `INSERT ... ON CONFLICT (...) DO UPDATE` with `RETURNING`.
- **MySQL / MariaDB**: `INSERT ... ON DUPLICATE KEY UPDATE` + chunked `SELECT` (only when a single unambiguous unique key matches `match_fields`).
- **Oracle / MSSQL**: `MERGE INTO ... USING (...)` + chunked `SELECT`.
- **Spanner**: `INSERT OR UPDATE ... THEN RETURN` for primary-key matches only.
- **Fallback** (`SELECT` + partition + `add_many` / `update_many`): triggered by `no_merge=True`, non-unique `match_fields`, duplicate match keys in the batch, mapper events, populated relationships, joined-table inheritance, or `StoredObject` columns.

## 1.13+ Behavioral Changes

All items below reflect prerelease `1.13.0rc1` (not yet in final `1.12.0`):

- **`exists()`**: Executes `SELECT 1 ... LIMIT 1` via `_get_exists_stmt()` instead of `count() > 0`. Tests mocking `count()` to intercept `exists()` must mock `exists()` (or `_execute()`).
- **`QueryRepository` counting**: `count()` / `_get_count_stmt()` strips `LIMIT`, `OFFSET`, and `ORDER BY` so paginated `get_many_and_count()` counts ignore page bounds. Empty first pages skip redundant fallback counts, and basic counting short-circuits when `count == 0`.
- **`delete_where()` / `delete_many()`**: Check `dialect.delete_returning` and table `implicit_returning`. Without eager loaders or `load=`, they issue a single `DELETE ... RETURNING` and expunge returned rows so attributes stay readable with `expire_on_commit=True`.
- **`prefer_any_dialects`**: Defaults to `("postgresql", "cockroachdb", "duckdb")`. Falls back to `IN` / `NOT IN` when values need bind processing (enums, string IDs on UUID columns) or for `TypeDecorator` columns (other than unmodified `GUID`) and all-`None` inputs. Override `prefer_any_dialects = ("postgresql",)` on a subclass to keep `IN (...)` on DuckDB or CockroachDB.
- **`bind_group` on writes**: `add`, `add_many`, `upsert`, `update_many`, and fallback `upsert_many` (plus post-commit refreshes and cache invalidation) honor resolved `bind_group`.
- **Exception classification (breaking)**: Non-integrity `StatementError` subclasses (`OperationalError`, `ProgrammingError`, `DataError`, `InterfaceError`, plain `StatementError`) raise `RepositoryError` instead of `IntegrityError`. Only constraint violations raise `IntegrityError` / `DuplicateKeyError` / `ForeignKeyError`.
