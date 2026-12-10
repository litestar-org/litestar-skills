# Repository Patterns

Advanced Alchemy names collection reads `get_many()` and
`get_many_and_count()`. Do not introduce `list()` or `list_and_count()`; those
aliases are deprecated and scheduled for removal in 2.0.

## Repository Types

Advanced Alchemy provides three async repository variants:

| Repository | Use Case |
| --- | --- |
| `SQLAlchemyAsyncRepository` | Standard async CRUD operations |
| `SQLAlchemyAsyncSlugRepository` | CRUD + automatic slug generation via `get_available_slug()` |
| `SQLAlchemyAsyncQueryRepository` | Complex read-only queries (no model_type required) |

```python
from advanced_alchemy.repository import (
    SQLAlchemyAsyncRepository,
    SQLAlchemyAsyncSlugRepository,
    SQLAlchemyAsyncQueryRepository,
)
```

## Basic Repository

```python
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from app.db import models as m


class UserRepository(SQLAlchemyAsyncRepository[m.User]):
    """User repository."""

    model_type = m.User
```

## Slug Repository

For models using `SlugKey` mixin:

```python
from advanced_alchemy.repository import SQLAlchemyAsyncSlugRepository
from app.db import models as m


class ArticleRepository(SQLAlchemyAsyncSlugRepository[m.Article]):
    """Article repository with slug support."""

    model_type = m.Article
```

This adds `get_available_slug()` which auto-generates unique slugs (e.g., `my-article`, `my-article-1`).

## Query Repository

For complex read-only queries that don't map to a single model:

```python
from advanced_alchemy.repository import SQLAlchemyAsyncQueryRepository


class ReportRepository(SQLAlchemyAsyncQueryRepository):
    """Read-only repository for complex reporting queries."""

    async def get_user_activity_summary(self, user_id):
        result = await self.session.execute(
            text("""
                SELECT u.email, COUNT(a.id) as activity_count
                FROM user_account u
                LEFT JOIN activity a ON a.user_id = u.id
                WHERE u.id = :user_id
                GROUP BY u.email
            """),
            {"user_id": user_id},
        )
        return result.mappings().first()
```

## In-Memory Test Repository

For unit-testing services without spinning up a real database, Advanced Alchemy ships mock repositories under `advanced_alchemy.repository.memory`. They share the production repository protocols (`SQLAlchemyAsyncRepositoryProtocol` / `SQLAlchemySyncRepositoryProtocol`), so any service that accepts a `repository_type` accepts the mock.

```python
from advanced_alchemy.repository.memory import (
    SQLAlchemyAsyncMockRepository,
    SQLAlchemyAsyncMockSlugRepository,
    SQLAlchemySyncMockRepository,
    SQLAlchemySyncMockSlugRepository,
)
```

Each class wraps a process-wide `SQLAlchemyMultiStore` keyed by model type, with `SQLAlchemyInMemoryStore` instances holding individual rows. Primary keys (including composite) are honored; foreign-key relationships are set via mapper introspection so that assigning a child populates `child.parent_id`. `get_one_or_none()` raises `MultipleResultsFoundError` when more than one row matches, matching real SQLAlchemy repositories.

### Substitution pattern

The idiomatic pattern is to subclass your service's inner `Repo` class, swap only the base, and set the same `model_type`:

```python
from advanced_alchemy.repository.memory import SQLAlchemyAsyncMockRepository
from app.domain.orders.services import OrderService
from app.db import models as m


class OrderMockRepo(SQLAlchemyAsyncMockRepository[m.Order]):
    model_type = m.Order


class OrderServiceForTest(OrderService):
    repository_type = OrderMockRepo
```

The session is still required (an `AsyncSession` instance) but the mock ignores it — a `create_autospec`-based `Dialect` placeholder is used internally, so passing any `AsyncSession` fixture works.

### Supported filter subset

`SQLAlchemyAsyncMockRepository._apply_filters` handles `LimitOffsetFilter`, `CursorFilter`, `BeforeAfterFilter`, `OnBeforeAfterFilter`, `InCollectionFilter`, `NotInCollectionFilter`, `SearchFilter`, `NotInSearchFilter`, `OrderByFilter`, `ExistsFilter`, `NotExistsFilter`, `RelationshipFilter`, `MultiFilter`, and `FilterSet` (raising `RepositoryError` for unsupported SQL expressions). `load` / `loader_options` / `execution_options` are accepted but ignored — eager loading is implicit because rows are Python objects.

### Fixture + test example

```python
import pytest
from advanced_alchemy.repository.memory import SQLAlchemyAsyncMockRepository
from app.db import models as m


class TaskMockRepo(SQLAlchemyAsyncMockRepository[m.Task]):
    model_type = m.Task


@pytest.fixture(autouse=True)
def _clear_mock_store() -> None:
    SQLAlchemyAsyncMockRepository.__database_clear__()


async def test_task_archive(async_session) -> None:
    repo = TaskMockRepo(session=async_session)
    task = await repo.add(m.Task(title="draft spec"))
    task.is_archived = True
    await repo.update(task)
    assert (await repo.get(task.id)).is_archived is True
```

### When NOT to use

The mock bypasses SQLAlchemy compilation entirely — dialect-specific SQL, `MergeStatement`, `OnConflictUpsert` (see [`operations.md`](operations.md)), and any `text(...)` query repository go unverified. Use the mock for service-layer logic (lifecycle hooks, validation, branching); switch to `pytest-databases` container fixtures for integration tests that must exercise real SQL, triggers, or Alembic migrations.

## Configuration Options

### model_type

Required for `SQLAlchemyAsyncRepository` and `SQLAlchemyAsyncSlugRepository`:

```python
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from app.db import models as m


class UserRepository(SQLAlchemyAsyncRepository[m.User]):
    """User repository with explicit model type."""

    model_type = m.User
```

### uniquify for Many-to-Many

When dealing with many-to-many relationships, set `uniquify=True` to automatically deduplicate related objects:

```python
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from app.db import models as m


class UserRepository(SQLAlchemyAsyncRepository[m.User]):
    """User repository with result deduplication for joins."""

    model_type = m.User
    uniquify = True
```

## Nested Repository Pattern

The idiomatic pattern is to define the repository as an inner class of the service:

```python
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from advanced_alchemy.service import SQLAlchemyAsyncRepositoryService
from app.db import models as m


class UserService(SQLAlchemyAsyncRepositoryService[m.User]):
    """User service with nested repository."""

    class Repo(SQLAlchemyAsyncRepository[m.User]):
        model_type = m.User

    repository_type = Repo
```

This keeps the repository definition co-located with the service that uses it and avoids standalone repository files for simple cases.

## Direct Repository Usage

When you need to use a repository outside a service (e.g., in tests or scripts):

```python
from sqlalchemy.ext.asyncio import AsyncSession


async def get_user_by_email(session: AsyncSession, email: str):
    """Fetch a single user directly through the repository."""
    repo = UserRepository(session=session)
    return await repo.get_one_or_none(email=email)
```

## Repository Methods Reference

Key methods available on all async repositories:

```python
instance = await repo.add(model_instance)
instances = await repo.add_many([model1, model2])

instance = await repo.get(id)
instance = await repo.get_or_none(id)
instance = await repo.get_one_or_none(email="x@y.com")

results = await repo.get_many()
results, count = await repo.get_many_and_count(*filters)

instance = await repo.update(model_instance)
instances = await repo.update_many([model1, model2])

instance = await repo.upsert(model_instance, match_fields=["email"])
instances = await repo.upsert_many(
    [model1, model2],
    match_fields=["email"],
    no_merge=False,
    chunk_size=None,
)

instance = await repo.delete(id)

exists = await repo.exists(email="x@y.com")
count = await repo.count()
```

### Bulk Upsert (`upsert_many`) Dispatch & Fallback Rules

`repo.upsert_many(data, *, match_fields=None, no_merge=False, chunk_size=None, ...)` uses `resolve_upsert_strategy()` from `advanced_alchemy.operations` to dispatch to the most efficient native bulk upsert statement for the active dialect whenever `match_fields` maps to a primary key or non-partial unique constraint/index:

- **PostgreSQL / SQLite / DuckDB / CockroachDB**: `INSERT ... ON CONFLICT (...) DO UPDATE` with `RETURNING` hydration.
- **MySQL / MariaDB**: `INSERT ... ON DUPLICATE KEY UPDATE` followed by a chunked `SELECT` hydration (only when the table has a single unambiguous unique key matching `match_fields`).
- **Oracle / SQL Server (MSSQL)**: `MERGE INTO ... USING (...)` followed by a chunked `SELECT` hydration.
- **Google Cloud Spanner**: `INSERT OR UPDATE ... THEN RETURN` when `match_fields` matches the primary key.
- **Automatic Fallback (`SELECT` + partition + `add_many`/`update_many`)**: Used when `no_merge=True` is passed, when `match_fields` cannot be proven unique on the dialect, when the input batch contains duplicate match keys, or when the model requires ORM unit-of-work lifecycle handling (mapper events, populated relationships, joined-table inheritance, or `FileObject` / `StoredObject` columns).

### `DELETE ... RETURNING`, `ANY`/`ALL` Defaults, and Error Classification (`1.13.0b5`)

- **`delete_where()` / `delete_many()`**: Check `dialect.delete_returning` and table `implicit_returning` instead of `dialect.delete_executemany_returning`. When no eager relationship loaders or `load=` apply, they execute a single `DELETE ... RETURNING` statement and detach returned rows before commit so instances stay readable with `expire_on_commit=True`.
- **`prefer_any_dialects`**: Defaults to `("postgresql", "cockroachdb", "duckdb")` for collection filters, `delete_many()`, and upsert matching, falling back to `IN` / `NOT IN` when values require column bind processing (such as enum members or string IDs against a `UUID` column). Set `prefer_any_dialects = ("postgresql",)` on a repository subclass to keep `IN (...)` on DuckDB or CockroachDB.
- **Exception classification (breaking)**: Non-integrity `StatementError` subclasses (`OperationalError`, `ProgrammingError`, `DataError`, `InterfaceError`, and plain `StatementError`) now raise `RepositoryError` instead of `IntegrityError`. Only constraint violations raise `IntegrityError` / `DuplicateKeyError` / `ForeignKeyError`.
